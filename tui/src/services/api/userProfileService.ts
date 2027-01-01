import { appConfig } from '../../config/appConfig';
import { resolveWorkspaceRoot } from '../../utils/workspacePath';

interface UserProviderSection {
  activeProvider: string;
  activeModel: string;
}

interface UserSettingsSection {
  theme: string;
  thinkingCollapsed: boolean;

  calmMode: boolean;
  defaultMode: 'build' | 'plan';
}

export interface UserProfile {
  provider: UserProviderSection;
  settings: UserSettingsSection;
  providerSettings?: Record<string, unknown>;
  lastActiveWorkspace: string;
  sessionCount: number;
  lastSessionTimestamp: string;
  updatedAt: string;
}

const DEFAULT_THEME = 'graphite';
const DEFAULT_MODE = 'build' as const;

const HYDRATE_MAX_ATTEMPTS = 0;
const HYDRATE_RETRY_MS = 1000;

let profileCache: UserProfile = getInitialProfile();
let hydrated = false;
let hydrateAttempts = 0;
let hydrateTimer: ReturnType<typeof setTimeout> | null = null;
let saveTimer: ReturnType<typeof setTimeout> | null = null;
const hydrationListeners: Array<(p: UserProfile) => void> = [];
const pendingSettingKeys = new Set<string>();

function getInitialProfile(): UserProfile {
  return {
    provider: {
      activeProvider: '',
      activeModel: '',
    },
    settings: {
      theme: DEFAULT_THEME,
      thinkingCollapsed: false,
      calmMode: false,
      defaultMode: DEFAULT_MODE,
    },
    providerSettings: {},
    lastActiveWorkspace: resolveWorkspaceRoot(),
    sessionCount: 1,
    lastSessionTimestamp: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  };
}

function applyServerPayload(payload: Record<string, unknown>): void {
  const prefs = (payload.preferences ?? {}) as Record<string, unknown>;
  const nextSettings: UserSettingsSection = { ...profileCache.settings };
  if (!pendingSettingKeys.has('theme') && typeof prefs.theme === 'string' && prefs.theme) {
    nextSettings.theme = prefs.theme;
  }
  if (!pendingSettingKeys.has('thinkingCollapsed') && typeof prefs.thinkingCollapsed === 'boolean') {
    nextSettings.thinkingCollapsed = prefs.thinkingCollapsed;
  }
  if (!pendingSettingKeys.has('calmMode') && typeof prefs.calmMode === 'boolean') {
    nextSettings.calmMode = prefs.calmMode;
  }
  if (!pendingSettingKeys.has('defaultMode') && (prefs.defaultMode === 'build' || prefs.defaultMode === 'plan')) {
    nextSettings.defaultMode = prefs.defaultMode;
  }
  const next: UserProfile = {
    ...profileCache,
    provider: {
      activeProvider: String(payload.activeProviderId ?? '') || profileCache.provider.activeProvider,
      activeModel: String(payload.activeModelId ?? '') || profileCache.provider.activeModel,
    },
    providerSettings:
      (payload.providerSettings as Record<string, unknown> | undefined) ?? profileCache.providerSettings,
    settings: nextSettings,
  };
  profileCache = next;
  hydrated = true;
  for (const cb of hydrationListeners.splice(0)) cb(next);
}

async function hydrateFromServer(): Promise<void> {
  try {
    const resp = await fetch(appConfig.buildUrl('/profile'), {
      signal: AbortSignal.timeout(appConfig.timeout.fetchMs),
    });
    if (!resp.ok) throw new Error(`profile fetch failed: HTTP ${resp.status}`);
    applyServerPayload((await resp.json()) as Record<string, unknown>);
  } catch {
    if (hydrateAttempts >= HYDRATE_MAX_ATTEMPTS) return;
    hydrateAttempts += 1;
    if (hydrateTimer) clearTimeout(hydrateTimer);
    hydrateTimer = setTimeout(() => {
      void hydrateFromServer();
    }, HYDRATE_RETRY_MS);
  }
}

function scheduleRemoteSave(settingKeys: string[]): void {
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const { theme, thinkingCollapsed, calmMode, defaultMode } = profileCache.settings;
    void fetch(appConfig.buildUrl('/profile/preferences'), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme, thinkingCollapsed, calmMode, defaultMode }),
    })
      .then((resp) => {
        if (resp.ok) {
          for (const key of settingKeys) pendingSettingKeys.delete(key);
        }
      })
      .catch(() => {});
  }, 500);
}

export const initUserProfileSync = (): void => {
  void hydrateFromServer();
};

export const onProfileHydrated = (cb: (p: UserProfile) => void): void => {
  if (hydrated) cb(profileCache);
  else hydrationListeners.push(cb);
};

export const loadUserProfile = (): UserProfile => profileCache;

export interface UserProfileUpdates {
  provider?: Partial<UserProviderSection>;
  settings?: Partial<UserSettingsSection>;
  providerSettings?: Record<string, unknown>;
  lastActiveWorkspace?: string;
  sessionCount?: number;
  lastSessionTimestamp?: string;
}

export const saveUserProfile = (updates: UserProfileUpdates): UserProfile => {
  const settingKeys = updates.settings ? Object.keys(updates.settings) : [];
  const updatedProfile: UserProfile = {
    ...profileCache,
    ...updates,
    provider: updates.provider ? { ...profileCache.provider, ...updates.provider } : profileCache.provider,
    settings: updates.settings ? { ...profileCache.settings, ...updates.settings } : profileCache.settings,
    updatedAt: new Date().toISOString(),
  };

  for (const key of settingKeys) pendingSettingKeys.add(key);
  profileCache = updatedProfile;
  if (settingKeys.length > 0) scheduleRemoteSave(settingKeys);
  return updatedProfile;
};
