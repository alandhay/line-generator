// Public surface of the reusable autocue. An MCP app entry imports from here
// and feeds `performance` from the host tool result — nothing else changes.
export { Autocue } from "./Autocue";
export type { AutocueProps } from "./Autocue";
export type { ResolveAudioUrl } from "./useAutocueEngine";
export * from "../types";
