"use strict";

module.exports = function codeBlock(
  value,
  { language = "", limit = Infinity, suffix = "" } = {},
) {
  let fence = "```";
  // A closing fence may be longer than the opener, so exceed every backtick run.
  for (const [run] of value.slice(0, limit).matchAll(/`+/g)) {
    if (run.length >= fence.length) {
      fence = run + "`";
    }
  }

  const available = limit - 2 * fence.length - language.length - 2;
  if (value.length > available) {
    if (available < suffix.length) {
      return suffix.trim().slice(0, limit);
    }
    value = value.slice(0, available - suffix.length) + suffix;
  }
  return `${fence}${language}\n${value}\n${fence}`;
};
