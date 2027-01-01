import { describe, expect, it } from 'vitest';
import * as envModule from '../src/config/environment';
import {
  ZENITH_BACKEND_URL,
  ZENITH_CONTEXT_ATTENTION,
  ZENITH_CONTEXT_PREPARING,
  ZENITH_CONTEXT_REQUIRED,
  ZENITH_GIT_CACHE_TTL,
  ZENITH_GIT_TIMEOUT,
  ZENITH_STARTUP_RETRIES,
  ZENITH_STARTUP_RETRY_DELAY_MS,
  ZENITH_STARTUP_RETRY_MAX_DELAY_MS,
  ZENITH_WS_MAX_RECONNECT,
  ZENITH_WS_PATH,
  ZENITH_WS_RECONNECT_DELAY,
  ZENITH_WS_RECONNECT_WAIT_MS,
  ZENITH_WS_RPC_TIMEOUT,
  ZENITH_WS_STALE_TIMEOUT_MS,
} from '../src/config/environment';

describe('environment configuration', () => {
  it('defines all required environment keys as direct constants', () => {
    expect(ZENITH_BACKEND_URL).toBeDefined();
    expect(ZENITH_WS_PATH).toBeDefined();
    expect(ZENITH_WS_RPC_TIMEOUT).toBeGreaterThan(0);
    expect(ZENITH_WS_MAX_RECONNECT).toBeGreaterThanOrEqual(0);
    expect(ZENITH_WS_RECONNECT_DELAY).toBeGreaterThan(0);
    expect(ZENITH_WS_STALE_TIMEOUT_MS).toBeGreaterThan(0);
    expect(ZENITH_WS_RECONNECT_WAIT_MS).toBeGreaterThan(0);
    expect(ZENITH_GIT_CACHE_TTL).toBeGreaterThan(0);
    expect(ZENITH_GIT_TIMEOUT).toBeGreaterThan(0);
    expect(ZENITH_STARTUP_RETRIES).toBeGreaterThanOrEqual(0);
    expect(ZENITH_STARTUP_RETRY_DELAY_MS).toBeGreaterThan(0);
    expect(ZENITH_STARTUP_RETRY_MAX_DELAY_MS).toBeGreaterThan(0);
    expect(ZENITH_CONTEXT_ATTENTION).toBeGreaterThan(0);
    expect(ZENITH_CONTEXT_PREPARING).toBeGreaterThan(0);
    expect(ZENITH_CONTEXT_REQUIRED).toBeGreaterThan(0);
  });

  it('does not export readDotEnv', () => {
    expect('readDotEnv' in envModule).toBe(false);
  });
});
