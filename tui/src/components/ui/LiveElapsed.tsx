import { Text } from 'ink';
import React from 'react';
import { useAnimationTick } from '../../context/AnimationContext';
import { formatDuration } from '../../utils/text';

interface LiveElapsedProps {
  startedAt: number;
  color?: string;
  prefix?: string;
  minMs?: number;
}

export const LiveElapsed: React.FC<LiveElapsedProps> = React.memo(
  ({ startedAt, color, prefix = '~ ', minMs = 1000 }) => {
    useAnimationTick();
    const elapsedMs = Math.max(minMs, Date.now() - startedAt);
    return (
      <Text color={color}>
        {prefix}
        {formatDuration(elapsedMs)}
      </Text>
    );
  },
);

LiveElapsed.displayName = 'LiveElapsed';
