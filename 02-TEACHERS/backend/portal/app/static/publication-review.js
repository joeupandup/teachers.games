"use strict";

const blockReason = document.getElementById("listing-block-reason");
const quarantine = document.getElementById("listing-also-quarantine");

if (blockReason && quarantine) {
  blockReason.addEventListener("change", () => {
    const unsafe = blockReason.value === "unsafe";
    quarantine.disabled = !unsafe;
    quarantine.checked = unsafe;
  });
}
