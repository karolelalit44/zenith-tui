import { render } from 'ink-testing-library';
import { describe, expect, it, vi } from 'vitest';
import { ContextModal } from '../src/screens/Context/ContextModal';
import { ThemeProvider } from '../src/theme/ThemeContext';

vi.mock('../src/hooks/useProvider', () => ({
  useProvider: () => ({
    activeProvider: {
      id: 'local_llm',
      meta: {
        id: 'local_llm',
        name: 'Local LLM',
        description: 'test local provider',
        defaultModel: 'oss-20b-Q8_0.gguf',
        fields: [],
        availableModels: [
          {
            id: 'oss-20b-Q8_0.gguf',
            name: 'oss-20b-Q8_0.gguf',
            context_window: 36864,
          },
        ],
      },
      config: { model: 'oss-20b-Q8_0.gguf' },
      isActive: true,
      isConfigured: true,
      isPopular: false,
      isCustomFlow: true,
      baseUrlStyle: '',
      supportsPromptCaching: false,
      supportsThinkingHeaders: false,
    },
  }),
}));

describe('ContextModal local runtime capacity', () => {
  it('falls back to runtime-reported local model capacity', () => {
    const { lastFrame } = render(
      <ThemeProvider>
        <ContextModal totalTokens={3072} runningEvents={[]} onClose={() => {}} contextInfo={null} />
      </ThemeProvider>,
    );

    expect(lastFrame()).toContain('3.1k / 36.9k');
  });
});
