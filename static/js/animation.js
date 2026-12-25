// ============================================================================
// CraftiPy — Animation & Scroll Reveals
// Respects prefers-reduced-motion
// ============================================================================

(function () {
  const prefersReducedMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;

  // ------------------------------------------------------------------
  // Scroll reveal for elements with class "reveal"
  // ------------------------------------------------------------------
  function initScrollReveals() {
    if (prefersReducedMotion) {
      // Immediately show all reveal elements
      document.querySelectorAll(".reveal").forEach((el) => {
        el.classList.add("visible");
      });
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.1, rootMargin: "0px 0px -50px 0px" }
    );

    document.querySelectorAll(".reveal").forEach((el) => {
      observer.observe(el);
    });
  }

  // ------------------------------------------------------------------
  // Theme preview transitions on the landing page
  // ------------------------------------------------------------------
  function initThemePreviews() {
    const cards = document.querySelectorAll(".theme-card");
    const iframe = document.getElementById("hero-preview");

    if (!cards.length || !iframe) return;

    const themeSrcdocs = {
      editorial_serif:
        "<html><body style='font-family:Georgia,serif;background:#FAF8F5;color:#1A1917;padding:2rem'><h1 style='font-family:Italiana,Georgia,serif'>Editorial Serif</h1><p>Warm paper, ink serif, hairline rules.</p></body></html>",
      swiss_grid:
        "<html><body style='font-family:Helvetica,sans-serif;background:#FFFFFF;color:#111111;padding:2rem'><h1 style='font-family:monospace;text-transform:uppercase;letter-spacing:0.05em'>SWISS GRID</h1><p>Monochrome, 12-col grid.</p></body></html>",
      tactile_brutalist:
        "<html><body style='font-family:Courier,monospace;background:#F0F0F0;color:#111111;padding:2rem;border:4px solid #111111'><h1>TACTILE BRUTALIST</h1><p style='border:2px solid #111111;box-shadow:4px 4px 0 #111111'>Hard shadows, tactile press.</p></body></html>",
      density_console:
        "<html><body style='font-family:Courier,monospace;background:#0D1117;color:#C9D1D9;padding:2rem'><h1>DENSITY CONSOLE</h1><p style='color:#58A6FF'>Dark IDE surface.</p></body></html>",
    };

    cards.forEach((card) => {
      card.addEventListener("mouseenter", () => {
        const theme = card.getAttribute("data-theme");
        const srcdoc = themeSrcdocs[theme];
        if (srcdoc) {
          iframe.srcdoc = srcdoc;
        }
      });
    });

    // Reset to blank when leaving all cards
    cards.forEach((card) => {
      card.addEventListener("mouseleave", () => {
        iframe.srcdoc =
          "<html><body style='font-family:system-ui,sans-serif;background:#ffffff;color:#111827;padding:2rem'><h1>Preview</h1><p>Hover over a theme to preview.</p></body></html>";
      });
    });
  }

  // ------------------------------------------------------------------
  // Initialize
  // ------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    initScrollReveals();
    initThemePreviews();
  });
})();
