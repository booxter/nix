/* global document, window, URL, fetch */
import { answerForm, reconsiderForm } from "./actions.js";
import { element, timestamp } from "./dom.js";

function jobLink(job, label) {
  return element("a", { href: "/jobs/" + job.id }, label);
}

function inboxItem(job) {
  const article = element("article", { class: "action-item" },
    element("div", { class: "item-heading" },
      element("span", { class: "service" }, job.service), element("span", { class: "badge" }, job.status)),
    element("h3", {}, jobLink(job, job.subject)),
    element("p", { class: "case-explanation" }, job.explanation));
  if (job.actions.answer && job.question) article.append(answerForm(job));
  if (job.nextStep) article.append(element("p", {}, job.nextStep));
  if (job.inspectionError) {
    article.append(element("details", {}, element("summary", {}, "Inspection problem"),
      element("p", {}, job.inspectionError)));
  }
  if (job.actions.reconsider && !job.pendingAction) article.append(reconsiderForm(job));

  const links = element("div", { class: "item-links" }, jobLink(job, "Details"));
  if (job.actions.remove) {
    links.append(element("a", { href: "/jobs/" + job.id + "/remove" }, "Remove from queue…"));
  }
  article.append(links);
  if (job.subject !== job.title) {
    article.append(element("details", { class: "release-name" },
      element("summary", {}, "Download name"), element("p", {}, job.title)));
  }
  return article;
}

const reviewGroups = [
  ["technical", "Technical failures", "Inspection, planning or import stopped. Check the error before retrying."],
  ["incomplete_release", "Incomplete releases", "The download is missing some or all of the required tracks."],
  ["unsupported_repair", "Unsupported repairs", "Repairr could not find a supported way to import these files."],
  ["unsafe_to_repair", "Unsafe mappings", "The files could not be matched safely to the library."],
  ["replacement_blocked", "Unverified replacements", "Repairr kept the existing files because it could not confirm an upgrade."],
  ["other", "Other stops", "Review the reason for each stop before trying again."],
];

function inboxSection(id, title, count) {
  return element("section", { id }, element("h2", {}, title, element("span", { class: "count" }, count)));
}

function showInbox(inbox, jobs, searching) {
  const questions = jobs.filter(job => job.inboxGroup === "input");
  const input = inboxSection("input", "Needs your input", questions.length);
  input.append(...questions.map(inboxItem));
  const review = inboxSection("review", "Needs review", jobs.length - questions.length);
  for (const [key, title, description] of reviewGroups) {
    const items = jobs.filter(job => job.inboxGroup === key);
    if (!items.length) continue;
    const group = element("details", { class: "review-group" },
      element("summary", {}, title, element("span", { class: "count" }, items.length)),
      element("p", { class: "view-description" }, description),
      ...items.map(inboxItem));
    group.open = key === "technical" || searching;
    review.append(group);
  }
  inbox.append(input, review);
  // The browser may have tried to follow the fragment before the API returned.
  if (window.location.hash === "#review") review.scrollIntoView();
  if (window.location.hash === "#input") input.scrollIntoView();
}

function activityRow(job) {
  const explanation = element("td", {}, job.explanation);
  if (job.nextStep) explanation.append(element("small", {}, job.nextStep));
  return element("tr", {},
    element("td", {}, element("span", { class: "service" }, job.service)),
    element("td", {}, jobLink(job, job.subject)), element("td", {}, job.status),
    explanation, element("td", {}, timestamp(job.updatedAt)));
}

async function loadListing(list) {
  const status = list.querySelector('[role="status"]');
  const url = new URL(list.dataset.api, window.location.href);
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error();
    const jobs = await response.json();
    const inbox = list.querySelector(".action-inbox");
    document.querySelector('[data-count="input"]').textContent = response.headers.get("X-Input-Count");
    document.querySelector('[data-count="review"]').textContent = response.headers.get("X-Review-Count");

    const query = url.searchParams.get("q")?.trim();
    status.className = "result-count";
    status.textContent = jobs.length + (jobs.length === 1 ? " item" : " items");
    if (query) status.append(" matching “" + query + "”");
    if (jobs.length === 0) {
      if (inbox && !query) {
        inbox.append(element("div", { class: "empty" }, element("h2", {}, "Nothing needs your attention right now."),
          element("p", {}, "Other downloads may still be waiting or processing. ",
            element("a", { href: "/activity" }, "See queue activity (" + response.headers.get("X-Activity-Count") + ")"))));
      } else {
        list.append(element("p", { class: "empty" }, "No entries match this view."));
      }
    } else if (inbox) {
      showInbox(inbox, jobs, Boolean(query));
    } else {
      list.querySelector("tbody").append(...jobs.map(activityRow));
      list.querySelector(".table-wrap").hidden = false;
    }
  } catch {
    status.textContent = "Could not load items. Refresh the page to try again.";
  }
}

loadListing(document.getElementById("listing"));
