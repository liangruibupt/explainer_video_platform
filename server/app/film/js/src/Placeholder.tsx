import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";

// Shared by the placeholder chapters until G2/G3 replace them.
export const Placeholder: React.FC<{ title: string; hue: number }> = ({ title, hue }) => {
  const frame = useCurrentFrame();
  const x = interpolate(frame, [0, 450], [10, 90]);
  return (
    <AbsoluteFill style={{ background: `hsl(${hue} 50% 12%)`, color: "white", fontFamily: "sans-serif" }}>
      <div style={{ position: "absolute", left: `${x}%`, top: "50%", width: 40, height: 40,
                    borderRadius: 20, background: `hsl(${hue} 90% 60%)` }} />
      <div style={{ margin: "auto", fontSize: 72 }}>{title}</div>
    </AbsoluteFill>
  );
};
