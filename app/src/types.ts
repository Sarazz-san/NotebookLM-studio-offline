export type ArtifactType = "audio" | "video" | "slide-deck" | "infographic" | "mind-map" | "quiz" | "flashcards" | "data-table" | "report" | "fantasy-map" | "file" | string;
export type ArtifactState = "remote" | "downloaded" | "failed";
export interface Notebook { id: string; title: string; counts: Record<string, number>; downloaded: number; artifacts_unavailable?: boolean; listing_error?: string; }
export interface ArtifactFile { path: string; format: string; size: number; sha256: string; }
export interface Artifact { id: string; type: ArtifactType; title: string; created_at?: string | null; source_updated_at?: string | null; size?: number | null; state: ArtifactState; files?: ArtifactFile[]; }
