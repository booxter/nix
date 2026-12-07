"use strict";

module.exports = function codeBlock(value) {
  let fence = "```";
  // A closing fence may be longer than the opener, so exceed every backtick run.
  for (const [run] of value.matchAll(/`+/g)) {
    if (run.length >= fence.length) {
      fence = run + "`";
    }
  }

  return `${fence}\n${value}\n${fence}`;
};
