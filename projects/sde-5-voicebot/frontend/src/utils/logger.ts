const SENSITIVE_KEY_PATTERN =
  /(token|secret|password|authorization|apikey|api_key|credential|cookie|screencontext|rawaudio)/i;

const SECRET_VALUE_PATTERN =
  /(bearer\s+[a-z0-9\-._~+/]+=*|sk-[a-z0-9]{10,}|ghp_[a-z0-9]{10,})/gi;

export function redactSensitiveValue(value: unknown): unknown {
  if (typeof value === 'string') {
    return value.replace(SECRET_VALUE_PATTERN, '[REDACTED]');
  }
  if (Array.isArray(value)) {
    return value.map((item) => redactSensitiveValue(item));
  }
  if (value !== null && typeof value === 'object') {
    const output: Record<string, unknown> = {};
    for (const [key, val] of Object.entries(value)) {
      if (SENSITIVE_KEY_PATTERN.test(key)) {
        output[key] = '[REDACTED]';
      } else {
        output[key] = redactSensitiveValue(val);
      }
    }
    return output;
  }
  return value;
}

export interface SafeLogEntry {
  level: 'info' | 'warn' | 'error';
  scope: string;
  message: string;
  metadata?: unknown;
}

export function createSafeLogEntry(
  level: 'info' | 'warn' | 'error',
  scope: string,
  message: string,
  metadata?: unknown,
  redactPii = true,
): SafeLogEntry {
  return {
    level,
    scope,
    message: String(redactSensitiveValue(message)),
    metadata:
      metadata === undefined
        ? undefined
        : redactPii
          ? redactSensitiveValue(metadata)
          : metadata,
  };
}

export const safeLogger = {
  info(scope: string, message: string, metadata?: unknown): void {
    const entry = createSafeLogEntry('info', scope, message, metadata, true);
    if (import.meta.env.DEV) {
      console.info(`[${entry.scope}] ${entry.message}`, entry.metadata ?? '');
    }
  },
  warn(scope: string, message: string, metadata?: unknown): void {
    const entry = createSafeLogEntry('warn', scope, message, metadata, true);
    if (import.meta.env.DEV) {
      console.warn(`[${entry.scope}] ${entry.message}`, entry.metadata ?? '');
    }
  },
  error(scope: string, message: string, metadata?: unknown): void {
    const entry = createSafeLogEntry('error', scope, message, metadata, true);
    if (import.meta.env.DEV) {
      console.error(`[${entry.scope}] ${entry.message}`, entry.metadata ?? '');
    }
  },
};
