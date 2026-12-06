// Calls page keypad: tapping a key types it into the number box. The form itself (POST
// /calls/dial) works without this script; typing on the keyboard works too.
"use strict";
(() => {
  const pad = document.getElementById("dialpad");
  const box = document.getElementById("dial-phone");
  if (!pad || !box) return;
  pad.hidden = false;
  const max = Number(box.getAttribute("maxlength")) || 20;
  let held = null;

  const press = (key) => {
    if (key === "back") box.value = box.value.slice(0, -1);
    else if (key === "+" && box.value !== "") return;          // "+" only at the start
    else if (box.value.length < max) box.value += key;
  };

  pad.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-key]");
    if (b) press(b.dataset.key);
  });
  // Hold the delete key to clear the whole number.
  pad.addEventListener("pointerdown", (e) => {
    const b = e.target.closest("button[data-key='back']");
    if (b) held = setTimeout(() => { box.value = ""; held = null; }, 600);
  });
  const release = () => { if (held) { clearTimeout(held); held = null; } };
  pad.addEventListener("pointerup", release);
  pad.addEventListener("pointerleave", release);
})();
