// Built-in title section: used for every plan section that has no module, or whose module failed
// to load / set up / update. Shows the plan's heading, body, hotspots and specs; the camera comes
// from the plan's camera keys (site.js applies them before update). Same rules as section modules.

export function makeFallback(section) {
  let spots = [];
  return {
    id: section.id,
    fallback: true,
    setup(ctx) {
      spots = [];
      for (const h of section.hotspots || []) {
        try {
          const target = h.asset ? { asset: h.asset, part: h.part } : h.part;
          spots.push({ h: ctx.kit.hotspot(target, h.label, h.text), at: h.at ?? 0.4 });
        } catch (e) { /* unknown part: validate_plan reports it; skip the label here */ }
      }
    },
    update(ctx, p) {
      const k = ctx.kit;
      k.textIn('kicker', p, 0, 0.06);
      k.textIn('heading', p, 0, 0.08);
      k.textIn('body', p, 0.03, 0.1);
      for (const s of spots) s.h.show(k.reveal(p, s.at, 0.08) * (1 - k.reveal(p, 0.94, 0.06)));
      if (section.specs && section.specs.length) k.specTable('aside', section.specs, p, 0.12, 0.5);
    },
    teardown() {},
  };
}
