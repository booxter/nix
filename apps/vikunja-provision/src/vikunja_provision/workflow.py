from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from vikunja_provision.api import Vikunja
from vikunja_provision.distribution import TokenDistribution
from vikunja_provision.models import (
    Account,
    Bot,
    BotSpec,
    Credentials,
    Declaration,
    Project,
    ProvisionError,
    Share,
    Token,
)
from vikunja_provision.storage import CredentialStore

READ_WRITE = 1


@dataclass(frozen=True)
class BotPlan:
    spec: BotSpec
    bot: Bot | None
    project: Project
    share: Share | None


@dataclass(frozen=True)
class Plan:
    owner: Account | BotPlan
    token: Token | None
    credentials: Credentials | None
    retiring_token: Token | None
    issue_token: bool
    changes: list[str]


def _plan_owner(spec: str | BotSpec, api: Vikunja, changes: list[str]) -> Account | BotPlan:
    if isinstance(spec, str):
        account = api.current_user()
        if account.username != spec:
            raise ProvisionError(f"Wrong Vikunja account. Sign in as {spec}")

        return account

    bot = next((bot for bot in api.bots() if bot.username == spec.username), None)
    project = _default_project(api)
    share = next((s for s in api.shares(project.id) if s.username == spec.username), None)

    if bot is None:
        changes.append(f"create bot {spec.username}")
    elif bot.name != spec.name or bot.status != 0:
        changes.append(f"update bot {spec.username} (name and active status)")

    if _needs_share(share):
        changes.append(f"grant read-write access to Default ({project.id})")

    return BotPlan(spec, bot, project, share)


def plan(
    desired: Declaration,
    api: Vikunja,
    store: CredentialStore,
    *,
    rotate_token: bool,
    now: datetime,
) -> Plan:
    if desired.token.expires_at <= now:
        raise ProvisionError("Token expiry must be in the future")

    changes: list[str] = []
    owner = _plan_owner(desired.owner, api, changes)
    account = owner.bot if isinstance(owner, BotPlan) else owner
    credentials = store.load()
    if rotate_token and credentials is not None and credentials.previous_token_id is not None:
        raise ProvisionError("A token rotation is pending; retry without --rotate-token")

    if credentials is not None and (
        credentials.server != desired.server_url
        or account is None
        or credentials.owner_id != account.id
    ):
        raise ProvisionError("SOPS credentials belong to a different server or account")

    tokens = api.tokens(account.id) if account is not None else []
    token = _managed_token(tokens, credentials, desired.token.title)
    retiring_token = next(
        (
            item
            for item in tokens
            if credentials is not None and item.id == credentials.previous_token_id
        ),
        None,
    )
    issue_token = rotate_token or token is None
    if not rotate_token:
        _check_existing_token(token, credentials, desired)

    if issue_token:
        changes.append(f"{'rotate' if token else 'issue'} token {desired.token.title}")
    if retiring_token is not None:
        changes.append(f"revoke previous token {retiring_token.id}")

    return Plan(
        owner=owner,
        token=token,
        credentials=credentials,
        retiring_token=retiring_token,
        issue_token=issue_token,
        changes=changes,
    )


def _needs_share(share: Share | None) -> bool:
    return share is None or share.permission != READ_WRITE


def _default_project(api: Vikunja) -> Project:
    # Vikunja also lists favorites and saved filters as projects with negative IDs.
    matches = [
        project
        for project in api.projects()
        if project.id > 0 and project.parent_project_id == 0 and project.title == "Default"
    ]
    if len(matches) != 1:
        raise ProvisionError("Expected exactly one top-level project named Default")

    return matches[0]


def _check_existing_token(
    token: Token | None, credentials: Credentials | None, desired: Declaration
) -> None:
    if token is None and credentials is None:
        return

    if token is None or credentials is None or credentials.token_id != token.id:
        raise ProvisionError("Remote token and saved credentials differ; use --rotate-token")

    if not token.matches(desired.token):
        raise ProvisionError("Token title, permissions or expiry changed; use --rotate-token")


def _managed_token(
    tokens: list[Token], credentials: Credentials | None, title: str
) -> Token | None:
    named = [
        token
        for token in tokens
        if token.title == title
        and (credentials is None or token.id != credentials.previous_token_id)
    ]
    if len(named) > 1:
        raise ProvisionError(
            "Multiple tokens have the declared title; resolve the duplicates first"
        )

    saved = next(
        (token for token in tokens if credentials is not None and token.id == credentials.token_id),
        None,
    )
    if saved is not None and named and saved.id != named[0].id:
        raise ProvisionError("The declared token title is already used by another token")

    # Follow the saved ID across title changes so rotation also revokes the old token.
    return saved or (named[0] if named else None)


def _apply_bot(prepared: BotPlan, api: Vikunja) -> Bot:
    bot = prepared.bot
    if bot is None:
        bot = api.create_bot(prepared.spec)
    elif bot.name != prepared.spec.name or bot.status != 0:
        api.update_bot(bot, prepared.spec)

    if _needs_share(prepared.share):
        api.set_share(
            prepared.project.id,
            Share(username=bot.username, permission=READ_WRITE),
            exists=prepared.share is not None,
        )

    return bot


def apply(
    desired: Declaration,
    prepared: Plan,
    api: Vikunja,
    store: CredentialStore,
    distribution: TokenDistribution | None = None,
) -> None:
    owner = prepared.owner
    account = _apply_bot(owner, api) if isinstance(owner, BotPlan) else owner
    credentials = prepared.credentials
    retiring_token = prepared.retiring_token
    if prepared.issue_token:
        issued = api.issue_token(account.id, desired.token)
        retiring_token = prepared.token
        credentials = Credentials(
            server=desired.server_url,
            owner_id=account.id,
            token_id=issued.id,
            token=issued.token,
            previous_token_id=retiring_token.id if retiring_token is not None else None,
        )
        _save_issued(credentials, api, store)

    assert credentials is not None
    if distribution is not None:
        distribution.publish(credentials)

    # Keep the old token active until the replacement is saved on every selected seat.
    if retiring_token is not None:
        try:
            api.delete_token(retiring_token.id)
        except ProvisionError as error:
            raise ProvisionError(
                f"New credentials saved, but previous token {retiring_token.id} was not revoked; "
                "retry without --rotate-token"
            ) from error

    if credentials.previous_token_id is not None:
        store.save(credentials.model_copy(update={"previous_token_id": None}))


def _save_issued(credentials: Credentials, api: Vikunja, store: CredentialStore) -> None:
    try:
        store.save(credentials)
    except (OSError, ProvisionError) as error:
        try:
            api.delete_token(credentials.token_id)
        except ProvisionError:
            raise ProvisionError(
                f"Could not save credentials; newly issued token {credentials.token_id} "
                "may remain active"
            ) from error
        raise ProvisionError(
            "Could not save credentials; revoked the newly issued token"
        ) from error
