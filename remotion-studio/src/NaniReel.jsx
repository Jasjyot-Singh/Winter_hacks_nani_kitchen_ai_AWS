import React from 'react';
import { AbsoluteFill, useCurrentFrame, useVideoConfig, spring, interpolate } from 'remotion';

export const NaniReel = ({ title, steps }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const stepIndex = Math.min(steps.length - 1, Math.floor(frame / 90));
  const localFrame = frame % 90;

  const popScale = spring({ frame: localFrame, fps, config: { damping: 12, stiffness: 160 } });
  const titleOpacity = interpolate(frame, [0, 15, 65, 80], [0, 1, 1, 0], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ backgroundColor: '#1E293B', justifyContent: 'space-between', padding: 60 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{
          backgroundColor: '#1E293B',
          border: '3px solid #EA580C',
          color: '#FFFFFF',
          padding: '12px 24px',
          borderRadius: 24,
          fontSize: 32,
          fontWeight: 800,
          transform: `scale(${popScale})`
        }}>
          {steps[stepIndex]?.label}
        </div>
      </div>

      <div style={{
        opacity: titleOpacity,
        backgroundColor: '#EA580C',
        color: '#FFFFFF',
        padding: '24px 36px',
        borderRadius: 32,
        fontSize: 52,
        fontWeight: 900,
        textAlign: 'center',
        alignSelf: 'center'
      }}>
        {title}
      </div>

      <div style={{
        backgroundColor: 'rgba(15, 23, 42, 0.82)',
        color: '#FDE047',
        padding: '24px 36px',
        borderRadius: 28,
        fontSize: 48,
        fontWeight: 800,
        textAlign: 'center',
        transform: `scale(${popScale})`
      }}>
        {steps[stepIndex]?.caption}
      </div>
    </AbsoluteFill>
  );
};

