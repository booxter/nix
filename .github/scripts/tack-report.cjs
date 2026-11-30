"use strict";

module.exports = function failedInputs(report) {
  if (
    report?.kind !== "tack-update" ||
    !Array.isArray(report.pins) ||
    report.pins.some(
      (pin) =>
        typeof pin?.name !== "string" ||
        typeof pin.status !== "string" ||
        (pin.error !== null && typeof pin.error !== "string"),
    )
  ) {
    throw new Error("Invalid tack update report");
  }
  return report.pins.filter((pin) => pin.error !== null);
};
