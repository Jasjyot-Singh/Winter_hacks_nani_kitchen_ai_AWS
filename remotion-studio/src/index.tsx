import React from "react";
import { Composition, registerRoot } from "remotion";
import { NaniKitchenReel, ReelOverlayProps } from "./NaniKitchenReel";

const defaults: ReelOverlayProps = {
  title: "Nani's Kitchen Special",
  subtitle: "Nani's Kitchen",
  titleFontFamily: "DM Serif Display",
  accent: "#EA580C",
  themes: {},
  phrases: [],
  steps: [],
  chips: [],
  sectionCuts: [],
  beats: [],
  vfx: { level: "subtle", particles: "none", lightLeaks: true, progressBar: true },
  showStepBadges: true,
  showTitle: true,
  showOutro: true,
  outroText: "Made with Nani's Kitchen AI",
  fonts: [],
  durationSec: 6,
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition<ReelOverlayProps>
      id="NaniKitchenStudioReel"
      component={NaniKitchenReel}
      durationInFrames={180}
      fps={30}
      width={720}
      height={1280}
      defaultProps={defaults}
      calculateMetadata={({ props }) => {
        const merged = { ...defaults, ...props };
        return {
          durationInFrames: Math.max(45, Math.round((merged.durationSec || 6) * 30)),
          props: merged,
        };
      }}
    />
  );
};

registerRoot(RemotionRoot);
