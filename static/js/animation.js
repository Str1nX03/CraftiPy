// ============================================================================
// CraftiPy — Landing page motion & theme preview interactions
// Respects prefers-reduced-motion
// ============================================================================

(function () {
  "use strict";

  const prefersReducedMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;

  // ------------------------------------------------------------------
  // Scroll reveal for elements with class "reveal"
  // ------------------------------------------------------------------
  function initScrollReveals() {
    const elements = document.querySelectorAll(".reveal");
    if (!elements.length) return;

    if (prefersReducedMotion || !("IntersectionObserver" in window)) {
      elements.forEach((el) => el.classList.add("visible"));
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
      { threshold: 0.1, rootMargin: "0px 0px -40px 0px" }
    );

    elements.forEach((el) => observer.observe(el));
  }

  // ------------------------------------------------------------------
  // Hero headline typewriter — preserves the accent span markup
  // ------------------------------------------------------------------
  function initTypewriter() {
    const heading = document.querySelector(".hero-content h1");
    if (!heading) return;

    const segments = Array.from(heading.querySelectorAll(".type-seg"));
    if (!segments.length) return;

    if (prefersReducedMotion) {
      heading.classList.add("typing-done");
      return;
    }

    const fullText = segments
      .map((seg) => seg.dataset.text || seg.textContent)
      .join("");
    heading.setAttribute("aria-label", fullText);

    const texts = segments.map((seg) => seg.dataset.text || seg.textContent);
    segments.forEach((seg) => {
      seg.textContent = "";
    });

    let segIndex = 0;
    let charIndex = 0;

    function tick() {
      if (segIndex >= segments.length) {
        heading.classList.add("typing-done");
        return;
      }

      const segment = segments[segIndex];
      const text = texts[segIndex];

      if (charIndex < text.length) {
        segment.textContent += text.charAt(charIndex);
        charIndex += 1;
        setTimeout(tick, 26);
      } else {
        segIndex += 1;
        charIndex = 0;
        setTimeout(tick, 80);
      }
    }

    setTimeout(tick, 260);
  }

  // ------------------------------------------------------------------
  // Theme preview transitions on the landing page
  // ------------------------------------------------------------------
  function initThemePreviews() {
    const cards = Array.from(document.querySelectorAll(".theme-card"));
    const iframe = document.getElementById("hero-preview");
    const container = document.getElementById("theme-grid");
    const themeLabel = document.getElementById("hero-theme-label");

    if (!cards.length || !iframe) return;

    const themeNames = {
      editorial_serif: "Editorial Serif",
      swiss_grid: "Swiss Grid",
      tactile_brutalist: "Tactile Brutalist",
      density_console: "Density Console",
    };

    const themeSrcdocs = {
      editorial_serif:
        "<!doctype html><html><head><meta charset='utf-8'><style>*{box-sizing:border-box}body{margin:0;padding:1.5rem;font-family:Georgia,'Times New Roman',serif;background:#FAF8F5;color:#1A1917}.k{font:600 .58rem/1 monospace;letter-spacing:.14em;text-transform:uppercase;color:#6E655E;margin-bottom:.9rem}.t{font-size:1.8rem;line-height:1.06;letter-spacing:-.02em;margin:0 0 .65rem;font-weight:600}.l{height:1px;background:#D8D3CB;margin:.75rem 0}.p{font-size:.78rem;line-height:1.65;color:#4a443d;margin:0 0 1rem}.b{display:inline-block;border:1px solid #1A1917;color:#1A1917;font-family:Helvetica,Arial,sans-serif;font-weight:700;font-size:.62rem;letter-spacing:.05em;text-transform:uppercase;padding:.4rem .65rem;text-decoration:none}.n{display:flex;gap:1rem;font:600 .55rem/1 monospace;letter-spacing:.1em;text-transform:uppercase;color:#8A6D3B;margin-bottom:.9rem}</style></head><body><div class='n'><span>Atelier</span><span>Essays</span><span>Index</span></div><div class='k'>Issue 04 / Craft</div><h1 class='t'>The quiet craft of typography.</h1><div class='l'></div><p class='p'>Warm paper, measured margins and hairline rules for stories that deserve to be read slowly.</p><a class='b' href='#'>Read the essay</a></body></html>",
      swiss_grid:
        "<!doctype html><html><head><meta charset='utf-8'><style>*{box-sizing:border-box}body{margin:0;padding:1.5rem;font-family:Helvetica,Arial,sans-serif;background:#fff;color:#111}.k{font:600 .58rem/1 monospace;letter-spacing:.12em;text-transform:uppercase;color:#666;margin-bottom:.9rem}.t{font-family:Impact,'Arial Narrow Bold',sans-serif;font-size:1.9rem;line-height:1;text-transform:uppercase;letter-spacing:-.02em;margin:0 0 .75rem}.r{display:flex;gap:.75rem;border-top:1px solid #111;padding-top:.75rem}.b{display:inline-block;background:#111;color:#fff;font-weight:700;font-size:.64rem;padding:.4rem .65rem;text-decoration:none}.s{display:grid;grid-template-columns:repeat(3,1fr);gap:.5rem;margin-top:1rem}.s i{display:block;height:2.4rem;border:1px solid #111;background:#f5f5f5}.s i:nth-child(2){background:#C41E3A}.s i:nth-child(3){background:#0047AB}</style></head><body><div class='k'>Swiss Grid / Theme 02</div><h1 class='t'>Clarity through type and grid.</h1><div class='r'><a class='b' href='#'>Explore work</a></div><div class='s'><i></i><i></i><i></i></div></body></html>",
      tactile_brutalist:
        "<!doctype html><html><head><meta charset='utf-8'><style>*{box-sizing:border-box}body{margin:0;padding:1.4rem;font-family:Courier,monospace;background:#F0F0F0;color:#111}.k{display:inline-block;border:2px solid #111;background:#fff;font-size:.55rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;padding:.2rem .4rem;margin-bottom:.8rem}.t{font-size:1.55rem;line-height:1.08;font-weight:800;text-transform:uppercase;margin:0 0 .8rem}.box{border:2px solid #111;background:#fff;box-shadow:4px 4px 0 #111;padding:.7rem;margin-bottom:.75rem;font-family:Helvetica,Arial,sans-serif;font-size:.72rem;line-height:1.5}.b{display:inline-block;border:2px solid #111;background:#FF0055;color:#111;box-shadow:3px 3px 0 #111;font-weight:800;font-size:.62rem;text-transform:uppercase;padding:.38rem .6rem;text-decoration:none}</style></head><body><div class='k'>Build 0.9 / Beta</div><h1 class='t'>Loud borders, honest shadows.</h1><div class='box'>Tactile controls, hard offset shadows and zero visual mush.</div><a class='b' href='#'>Launch tool</a></body></html>",
      density_console:
        "<!doctype html><html><head><meta charset='utf-8'><style>*{box-sizing:border-box}body{margin:0;padding:1.4rem;font-family:'Courier New',monospace;background:#0D1117;color:#C9D1D9}.k{font-size:.55rem;letter-spacing:.1em;text-transform:uppercase;color:#8B949E;margin-bottom:.8rem}.row{display:flex;align-items:center;gap:.45rem;margin-bottom:.7rem}.dot{width:7px;height:7px;background:#3FB950;border-radius:50%}.t{font-size:1.1rem;line-height:1.25;color:#58A6FF;margin:0 0 .8rem;font-weight:700}.g{display:grid;grid-template-columns:repeat(3,1fr);gap:.4rem;margin-bottom:.85rem}.c{border:1px solid #30363D;background:#161B22;padding:.45rem}.c b{display:block;font-size:1rem;color:#C9D1D9}.c span{font-size:.5rem;color:#8B949E;text-transform:uppercase}.b{display:inline-block;background:#58A6FF;color:#0D1117;font-weight:700;font-size:.58rem;padding:.35rem .55rem;text-decoration:none}</style></head><body><div class='row'><span class='dot'></span><span class='k'>cluster / us-east-1</span></div><h1 class='t'>System status: operational</h1><div class='g'><div class='c'><b>99.98%</b><span>Uptime</span></div><div class='c'><b>142ms</b><span>P95</span></div><div class='c'><b>0</b><span>Alerts</span></div></div><a class='b' href='#'>Inspect logs</a></body></html>",
    };

    let currentTheme = "swiss_grid";
    let fadeTimer = null;

    function showTheme(theme, card) {
      if (!theme) return;
      const changed = theme !== currentTheme;
      currentTheme = theme;

      cards.forEach((c) => c.classList.toggle("is-active", c === card));

      if (themeLabel) {
        themeLabel.textContent = themeNames[theme] || theme;
      }

      if (!changed || !themeSrcdocs[theme]) return;

      if (fadeTimer) clearTimeout(fadeTimer);

      if (prefersReducedMotion) {
        iframe.srcdoc = themeSrcdocs[theme];
        return;
      }

      iframe.style.opacity = "0";
      fadeTimer = setTimeout(() => {
        iframe.srcdoc = themeSrcdocs[theme];
        iframe.style.opacity = "1";
        fadeTimer = null;
      }, 140);
    }

    function resetPreview() {
      const defaultCard = cards.find(
        (card) => card.getAttribute("data-theme") === "swiss_grid"
      );
      if (defaultCard) showTheme("swiss_grid", defaultCard);
    }

    cards.forEach((card) => {
      const theme = card.getAttribute("data-theme");
      card.addEventListener("mouseenter", () => showTheme(theme, card));
      card.addEventListener("focusin", () => showTheme(theme, card));
      card.addEventListener("click", () => showTheme(theme, card));
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          showTheme(theme, card);
        }
      });
    });

    if (container) {
      container.addEventListener("mouseleave", resetPreview);
      container.addEventListener("focusout", (event) => {
        if (!container.contains(event.relatedTarget)) {
          resetPreview();
        }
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
        const x = (e.clientX || rect.width / 2) - rect.left;
        const y = (e.clientY || rect.height / 2) - rect.top;

        const ripple = document.createElement("span");
        ripple.style.position = "absolute";
        ripple.style.left = `${x}px`;
        ripple.style.top = `${y}px`;
        ripple.style.width = "0";
        ripple.style.height = "0";
        ripple.style.borderRadius = "50%";
        ripple.style.transform = "translate(-50%, -50%)";
        ripple.style.animation = "ripple 0.6s ease-out";
        ripple.style.pointerEvents = "none";
        ripple.style.background = btn.classList.contains("btn-primary") ||
          btn.classList.contains("btn-accent") ||
          btn.classList.contains("btn-danger")
          ? "rgba(255, 255, 255, 0.35)"
          : "rgba(214, 58, 32, 0.22)";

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
    initTypewriter();
  });
})();
