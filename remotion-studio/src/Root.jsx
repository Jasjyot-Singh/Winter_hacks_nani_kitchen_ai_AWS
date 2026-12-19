import React from 'react';
import { Composition } from 'remotion';
import { NaniReel } from './NaniReel';

export const RemotionRoot = () => (
  <Composition
    id="NaniReel"
    component={NaniReel}
    durationInFrames={270}
    fps={30}
    width={1080}
    height={1920}
    defaultProps={{
      title: "Nani's Kitchen Special",
      steps: [
        { label: "STEP 1/3", caption: "Fresh ingredients & prep" },
        { label: "STEP 2/3", caption: "Heating ghee & aromatics" },
        { label: "STEP 3/3", caption: "Slow-cooking to perfection" }
      ]
    }}
  />
);

