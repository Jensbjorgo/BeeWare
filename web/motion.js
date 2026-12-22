// Motion that shows what changed: new reports in the list and on the map, and XP gained.
// Without GSAP, or with reduced motion, every change is applied at once.
// A plain script like basemap.js, so app.js and its tests can use it without imports.
if (globalThis.gsap && globalThis.Flip) gsap.registerPlugin(Flip);

const reducedMotion = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)");
const canAnimate = () => Boolean(globalThis.gsap) && !reducedMotion?.matches;

// Cards carry data-flip-id, so Flip can pair each old card with its rebuilt copy.
function flipFeed(feed, rebuild) {
  const oldCards = canAnimate() && globalThis.Flip ? feed.querySelectorAll(".feed-card[data-flip-id]") : [];
  if (!oldCards.length) {
    rebuild();
    return;
  }
  const before = Flip.getState(oldCards);
  rebuild();
  Flip.from(before, {
    targets: feed.querySelectorAll(".feed-card[data-flip-id]"),
    duration: 0.5,
    ease: "power3.out",
    onEnter: (cards) =>
      gsap.fromTo(cards, { opacity: 0, y: -12 }, { opacity: 1, y: 0, duration: 0.45, ease: "power2.out", delay: 0.1, clearProps: "opacity,transform" }),
  });
}

// Leaflet positions the marker's outer element with a transform, so only the inner dot moves.
function dropMarker(marker) {
  const dot = marker.getElement?.()?.firstElementChild;
  if (!dot || !canAnimate()) return;
  gsap.fromTo(dot, { y: -18, scale: 0.6, opacity: 0 }, { y: 0, scale: 1, opacity: 1, duration: 0.6, ease: "back.out(2.2)", clearProps: "transform,opacity" });
}

// Fills the bar from the last value the user saw. A level-up fills it to the end first.
let xpTimeline = null;

function fillXp({ progress, xpLabel, levelLabel, from, to, delay = 0 }) {
  const show = (state) => {
    progress.max = state.range;
    progress.value = state.value;
  };
  xpTimeline?.kill();
  globalThis.gsap?.set(levelLabel, { clearProps: "transform" });
  if (!canAnimate() || !from || to.xp <= from.xp) {
    show(to);
    xpLabel.textContent = `${to.xp} XP`;
    levelLabel.textContent = `Level ${to.level}`;
    return;
  }

  const count = { xp: from.xp };
  const bar = { value: from.value };
  show(from);
  const timeline = gsap.timeline({ delay });
  xpTimeline = timeline;
  timeline.to(count, {
    xp: to.xp,
    duration: 0.9,
    ease: "power2.out",
    onUpdate: () => { xpLabel.textContent = `${Math.round(count.xp)} XP`; },
  }, 0);
  if (to.level > from.level) {
    timeline
      .to(bar, { value: from.range, duration: 0.45, ease: "power2.in", onUpdate: () => { progress.value = bar.value; } }, 0)
      .add(() => {
        levelLabel.textContent = `Level ${to.level}`;
        show({ range: to.range, value: 0 });
        bar.value = 0;
      })
      .fromTo(levelLabel, { scale: 1.35 }, { scale: 1, duration: 0.5, ease: "back.out(3)", clearProps: "transform" })
      .to(bar, { value: to.value, duration: 0.6, ease: "power2.out", onUpdate: () => { progress.value = bar.value; } }, "<");
  } else {
    levelLabel.textContent = `Level ${to.level}`;
    timeline.to(bar, { value: to.value, duration: 0.9, ease: "power2.out", onUpdate: () => { progress.value = bar.value; } }, 0);
  }
}
