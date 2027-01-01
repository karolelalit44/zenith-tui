import { Box, Text } from 'ink';
import React from 'react';
import { contentWidth } from '../../../constants/layout';
import { useTerminalDimensions } from '../../../hooks/useTerminalDimensions';
import { useTheme } from '../../../theme/ThemeContext';
import { parseStyledSegments } from '../../../utils/mentionTokens';

interface UserMessageBlockProps {
  prompt: string;
  model?: string;

  timestamp?: string;

  timestampLong?: string;
}

export const UserMessageBlock: React.FC<UserMessageBlockProps> = React.memo(
  ({ prompt, model, timestamp, timestampLong }) => {
    const { theme } = useTheme();
    const { columns } = useTerminalDimensions();

    const termCols = columns || process.stdout.columns || 80;
    const treatedWidth = contentWidth(termCols);

    const displayTime = termCols >= 80 ? (timestampLong ?? timestamp ?? '') : (timestamp ?? '');

    const modelLabel = model ?? '';

    return (
      <Box flexDirection="column" width={treatedWidth} marginTop={0} marginBottom={1}>
        {}
        <Box
          flexDirection="row"
          width={treatedWidth}
          backgroundColor={theme.colors.code.background}
          paddingX={2}
          paddingY={1}
        >
          <Box marginRight={1} flexShrink={0}>
            <Text color={theme.colors.text.emerald} bold>
              ❯
            </Text>
          </Box>
          <Box flexDirection="column" flexGrow={1} flexShrink={1}>
            <Text wrap="wrap">
              {parseStyledSegments(prompt).map((seg, i) => {
                if (seg.type === 'paste') {
                  return (
                    <Text key={i} color={theme.colors.status.info} bold>
                      [{`Pasted ${seg.pasteInfo}`}]
                    </Text>
                  );
                }
                if (seg.type === 'mention') {
                  return (
                    <Text key={i} italic color={theme.colors.status.accent}>
                      {seg.text}
                    </Text>
                  );
                }
                return (
                  <Text key={i} color={theme.colors.text.bright} bold>
                    {seg.text}
                  </Text>
                );
              })}
            </Text>
          </Box>
        </Box>

        {}
        <Box
          flexDirection="row"
          justifyContent="space-between"
          width={treatedWidth}
          marginTop={1}
          paddingLeft={1}
          paddingRight={2}
        >
          {modelLabel ? (
            <Text color={theme.colors.text.muted} wrap="truncate-end">
              ◇ <Text color={theme.colors.text.dim}>{modelLabel}</Text>
            </Text>
          ) : (
            <Text />
          )}

          {displayTime ? (
            <Text color={theme.colors.text.dim} wrap="truncate-end">
              {displayTime}
            </Text>
          ) : null}
        </Box>
      </Box>
    );
  },
);

UserMessageBlock.displayName = 'UserMessageBlock';
