/* Show and Hide beside a secret field, so a long key can be read back and checked. */
(function () {
  "use strict";
  function set(button, field, shown) {
    var name = button.getAttribute("data-reveal-name");
    field.type = shown ? "text" : "password";
    button.textContent = shown ? "Hide" : "Show";
    button.setAttribute("aria-label", (shown ? "Hide " : "Show ") + name);
  }
  document.addEventListener("click", function (e) {
    var button = e.target.closest("[data-reveal]");
    if (!button) return;
    var field = document.getElementById(button.getAttribute("data-reveal"));
    set(button, field, field.type === "password");
    field.focus();
  });
  // Sent as a password field, so the browser offers to save it as one.
  document.addEventListener("submit", function (e) {
    e.target.querySelectorAll("[data-reveal]").forEach(function (button) {
      set(button, document.getElementById(button.getAttribute("data-reveal")), false);
    });
  });
})();
