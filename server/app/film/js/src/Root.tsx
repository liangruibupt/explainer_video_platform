import React from "react";
import { Composition } from "remotion";
import { Ch1 } from "./Ch1";
import { Ch2 } from "./Ch2";
import { Ch5 } from "./Ch5";
import { ParticleField } from "./ParticleField";

// Each code chapter owns one file (Ch1.tsx, Ch2.tsx, Ch5.tsx); this file only registers them.
const common = { width: 1920, height: 1080, fps: 30, durationInFrames: 450 };

export const Root: React.FC = () => (
  <>
    <Composition id="Ch1" component={Ch1} {...common} />
    <Composition id="Ch2" component={Ch2} {...common} />
    <Composition id="Ch5" component={Ch5} {...common} />
    {/* Transparent particle overlay for G5 (chapter 6): render with --props='{"scene":"galaxy"}' and a png/prores alpha codec */}
    <Composition id="ParticleOverlay" component={ParticleField} {...common}
      defaultProps={{ scene: "galaxy" as const, transparent: true }} />
  </>
);
