// ============================================================================
// CraftiPy — Animation & Interaction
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
      { threshold: 0.1, rootMargin: "0px 0px -60px 0px" }
    );

    document.querySelectorAll(".reveal").forEach((el) => {
      observer.observe(el);
    });
  }

  // ------------------------------------------------------------------
  // Hero headline typewriter effect
  // ------------------------------------------------------------------
  function initTypewriter() {
    if (prefersReducedMotion) return;

    const heading = document.querySelector(".hero-content h1");
    if (!heading) return;

    const text = heading.textContent;
    heading.textContent = "";
    heading.setAttribute("aria-label", text);

    let i = 0;
    function type() {
      if (i < text.length) {
        heading.textContent += text.charAt(i);
        i++;
        setTimeout(type, 40);
      }
    }

    // Start after a short delay
    setTimeout(type, 500);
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
        "<html><body style='font-family:Georgia,serif;background:#FAF8F5;color:#1A1917;padding:2rem'><h1 style='font-family:Italiana,Georgia,serif;font-size:2.5rem;margin-bottom:1rem'>Editorial Serif</h1><p style='font-size:1.125rem;line-height:1.7'>Warm paper, ink serif, hairline rules — perfect for landing pages, blogs, and portfolios.</p></body></html>",
      swiss_grid:
        "<html><body style='font-family:Helvetica,sans-serif;background:#FFFFFF;color:#111111;padding:2rem'><h1 style='font-family:monospace;text-transform:uppercase;letter-spacing:0.1em;font-size:2rem;margin-bottom:1rem'>SWISS GRID</h1><p style='font-size:1rem;line-height:1.6'>High-contrast monochrome with vermilion/cobalt accent. Strict 12-column grid.</p></body></html>",
      tactile_brutalist:
        "<html><body style='font-family:Courier,monospace;background:#F0F0F0;color:#111111;padding:2rem;border:4px solid #111111'><h1 style='font-size:2.5rem;margin-bottom:1rem'>TACTILE BRUTALIST</h1><p style='border:2px solid #111111;box-shadow:4px 4px 0 #111111;display:inline-block;padding:1rem'>Bold borders & hard shadows</p></body></html>",
      density_console:
        "<html><body style='font-family:Courier,monospace;background:#0D1117;color:#C9D1D9;padding:2rem'><h1 style='font-size:2rem;margin-bottom:1rem;color:#58A6FF'>DENSITY CONSOLE</h1><p style='font-size:1rem;line-height:1.6'>Dark obsidian IDE surface with semantic status colors.</p></body></html>",
    };

    cards.forEach((card) => {
      card.addEventListener("mouseenter", () => {
        const theme = card.getAttribute("data-theme");
        const srcdoc = themeSrcdocs[theme];
        if (srcdoc) {
          iframe.style.opacity = "0";
          setTimeout(() => {
            iframe.srcdoc = srcdoc;
            iframe.style.opacity = "1";
          }, 150);
        }
      });
    });

    // Reset to blank when leaving all cards
    const container = document.getElementById("theme-grid");
    if (container) {
      container.addEventListener("mouseleave", () => {
        iframe.style.opacity = "0";
        setTimeout(() => {
          iframe.srcdoc =
            "<html><body style='font-family:system-ui,sans-serif;background:#ffffff;color:#111827;padding:2rem'><h1>Preview</h1><p>Hover over a theme to preview.</p></body></html>";
          iframe.style.opacity = "1";
        }, 150);
      });
    }
  }

  // ------------------------------------------------------------------
  // Button press ripple effect
  // ------------------------------------------------------------------
  function initButtonRipples() {
    document.querySelectorAll(".btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        if (prefersReducedMotion) return;
        const rect = btn.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;

        const ripple = document.createElement("span");
        ripple.style.position = "absolute";
        ripple.style.left = `${x}px`;
        ripple.style.top = `${y}px`;
        ripple.style.width = "0";
        ripple.style.height = "0";
        ripple.style.background = "rgba(255, 255, 255, 0.4)";
        ripple.style.borderRadius = "50%";
        ripple.style.transform = "translate(-50%, -50%)";
        ripple.style.animation = "ripple 0.6s ease-out";
        ripple.style.pointerEvents = "none";

        btn.style.position = "relative";
        btn.style.overflow = "hidden";
        btn.appendChild(ripple);

        setTimeout(() => ripple.remove(), 600);
      });
    });
  }

  // ------------------------------------------------------------------
  // Initialize
  // ------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    initScrollReveals();
    initThemePreviews();
    initButtonRipples();

    // Only run typewriter if not reduced motion
    if (!prefersReducedMotion) {
      initTypewriter();
    }
  });
})();
