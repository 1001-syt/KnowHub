export interface Box<T> { value: T }
export function wrap<T>(value: T): Box<T>;
export function wrap(value: unknown) { return { value }; }
