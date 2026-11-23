import { readFileSync } from "fs";

/** Options accepted by the loader. */
export interface LoadOptions {
  encoding?: string;
  retries: number;
}

export type Loader = (path: string) => string;

const DEFAULT_ENCODING = "utf-8";

/** Reads a file with retries. */
export function load(path: string, opts: LoadOptions): string {
  let attempt = 0;
  while (attempt < opts.retries) {
    try {
      return readFileSync(path, { encoding: DEFAULT_ENCODING as BufferEncoding });
    } catch (err) {
      attempt += 1;
    }
  }
  throw new Error(`could not read ${path}`);
}

export const double = (n: number) => n * 2;

export const summarize = (items: string[]) => {
  const joined = items.join(", ");
  const count = items.length;
  return `${count} items: ${joined}`;
};

function internalHelper(x: number): number {
  const y = x + 1;
  const z = y * 2;
  return z;
}

export class Cache<T> {
  private store = new Map<string, T>();
  #hits = 0;

  constructor(private readonly limit: number) {
    this.limit = limit;
  }

  get(key: string): T | undefined {
    this.#hits += 1;
    return this.store.get(key);
  }

  private evict(): void {
    const first = this.store.keys().next().value;
    if (first !== undefined) {
      this.store.delete(first);
    }
  }

  #bump(): void {
    this.#hits += 1;
  }

  set(key: string, value: T): void {
    if (this.store.size >= this.limit) {
      this.evict();
    }
    this.store.set(key, value);
  }
}