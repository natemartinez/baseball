import { BaseballApiError } from '../types/api';

/** Retries transient transport/server failures for idempotent play actions. */
export function isRetryableRequestError(error: unknown): boolean {
  if (error instanceof BaseballApiError) {
    return error.httpStatusCode >= 500 || error.httpStatusCode === 0;
  }
  return true;
}

export async function runIdempotentRequest<T>(
  action: () => Promise<T>,
  options: { maxAttempts?: number } = {},
): Promise<T> {
  const maxAttempts = Math.max(1, options.maxAttempts ?? 2);
  let lastError: unknown;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      return await action();
    } catch (error) {
      lastError = error;
      if (attempt >= maxAttempts - 1 || !isRetryableRequestError(error)) {
        throw error;
      }
    }
  }
  throw lastError;
}
