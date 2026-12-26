// Renders reference/openapi.json with the copy of Redoc served from this site, in the site's fonts
// and colours, and draws it again when the reader switches between light and dark.
(function () {
  "use strict";
  var mount = document.getElementById("redoc-schema");
  if (!mount || !window.Redoc) {
    return;
  }
  // Out of the article: Material's typesetting rules would restyle Redoc's headings and tables.
  var article = mount.closest(".md-content__inner");
  if (article) {
    article.parentNode.insertBefore(mount, article.nextSibling);
  }

  function token(name) {
    return getComputedStyle(document.body).getPropertyValue(name).trim();
  }

  function theme() {
    var text = token("--md-default-fg-color");
    var muted = token("--md-default-fg-color--light");
    var surface = token("--md-default-bg-color");
    var code = token("--md-code-bg-color");
    return {
      spacing: { unit: 5, sectionHorizontal: 32, sectionVertical: 24 },
      breakpoints: { small: "50rem", medium: "75rem", large: "105rem" },
      colors: {
        primary: { main: token("--md-typeset-a-color") },
        text: { primary: text, secondary: muted },
        border: { dark: token("--md-default-fg-color--lighter"), light: token("--md-default-fg-color--lightest") },
      },
      typography: {
        fontSize: "15px",
        lineHeight: "1.55",
        fontFamily: token("--md-text-font") || "Inter, sans-serif",
        headings: { fontFamily: token("--md-text-font") || "Inter, sans-serif", fontWeight: "600" },
        code: {
          fontFamily: token("--md-code-font") || "JetBrains Mono, monospace",
          fontSize: "13px",
          color: text,
          backgroundColor: code,
        },
        links: { color: token("--md-typeset-a-color") },
      },
      sidebar: { width: "260px", backgroundColor: surface, textColor: text },
      rightPanel: { backgroundColor: "#19191b", textColor: "#ededed", width: "40%" },
      codeBlock: { backgroundColor: "#141415" },
    };
  }

  function render(done) {
    mount.style.backgroundColor = token("--md-default-bg-color");
    mount.style.color = token("--md-default-fg-color");
    window.Redoc.init(
      mount.getAttribute("data-spec"),
      {
        theme: theme(),
        scrollYOffset: ".md-header",
        hideDownloadButton: true,
        hideHostname: true,
        expandResponses: "200,201",
        jsonSampleExpandLevel: 2,
        requiredPropsFirst: true,
        pathInMiddlePanel: true,
      },
      mount,
      done
    );
  }

  render();
  var scheme = document.body.getAttribute("data-md-color-scheme");
  new MutationObserver(function () {
    var now = document.body.getAttribute("data-md-color-scheme");
    if (now !== scheme) {
      scheme = now;
      // Drawing again starts at the top: return to the operation the reader was on.
      var place = window.location.hash;
      render(function () {
        if (place) {
          window.location.hash = "";
          window.location.hash = place;
        }
      });
    }
  }).observe(document.body, { attributes: true, attributeFilter: ["data-md-color-scheme"] });
})();
