import { Text } from 'ink';
import React from 'react';
import { SPINNER_FRAMES } from '../../constants/animation';
import { useAnimationTick } from '../../context/AnimationContext';

interface SpinnerProps {
  color?: string;
  bold?: boolean;
  suffix?: string;
}

export const Spinner: React.FC<SpinnerProps> = React.memo(({ color, bold = false, suffix = '' }) => {
  const tick = useAnimationTick();
  const frame = SPINNER_FRAMES[tick % SPINNER_FRAMES.length];
  if (color || bold) {
    return (
      <Text color={color} bold={bold}>
        {frame}
        {suffix}
      </Text>
    );
  }
  return (
    <>
      {frame}
      {suffix}
    </>
  );
});

Spinner.displayName = 'Spinner';
