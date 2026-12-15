import asyncio
import json
import sys

from houndarr.config import AppSettings
from houndarr.crypto import ensure_master_key
from houndarr.database import close_all_pools, set_db_path
from houndarr.services.instances import list_instances


async def main(data_dir: str) -> None:
    set_db_path(str(AppSettings(data_dir=data_dir).db_path))
    try:
        (instance,) = await list_instances(master_key=ensure_master_key(data_dir))
    finally:
        await close_all_pools()

    # The full instance includes the decrypted API key.
    print(
        json.dumps(
            {
                "id": instance.core.id,
                "name": instance.core.name,
                "search_order": instance.schedule.search_order,
                "lidarr_search_mode": instance.missing.lidarr_search_mode,
                "batch_size": instance.missing.batch_size,
                "cooldown_days": instance.missing.cooldown_days,
                "tag_filter_upgrade_exclude": instance.tag_filter.upgrade_exclude,
            }
        )
    )


asyncio.run(main(sys.argv[1]))
