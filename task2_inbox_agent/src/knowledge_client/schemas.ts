import { z } from "zod";
import type { KnowledgeCitation, KnowledgeLookupResult } from "../models/index.js";

export const Task1HealthResponseSchema = z.object({
  status: z.string().min(1),
  database: z.string().min(1),
  environment: z.string().min(1),
  last_sync_at: z.string().nullable().optional().default(null),
  article_count: z.number().int().nonnegative().optional().default(0),
  chunk_count: z.number().int().nonnegative().optional().default(0),
});
export type Task1HealthResponse = z.infer<typeof Task1HealthResponseSchema>;

export const Task1AskRequestSchema = z.object({
  question: z
    .string()
    .max(2000, "question must be at most 2000 characters")
    .transform((v) => v.trim())
    .refine((v) => v.length >= 1 && v.length <= 2000, {
      message: "question must not be blank",
    }),
  top_k: z.number().int().min(1).max(20).nullable().optional(),
  category: z.string().nullable().optional(),
  folder: z.string().nullable().optional(),
  include_images: z.boolean().optional(),
  max_distance: z.number().min(0).max(2).nullable().optional(),
});
export type Task1AskRequest = z.input<typeof Task1AskRequestSchema>;

export const Task1CitationResponseSchema = z.object({
  article_id: z.string().nullable().optional().default(null),
  title: z.string().nullable().optional().default(null),
  section_heading: z.string().nullable().optional().default(null),
  source_url: z.string().min(1),
  chunk_kind: z.string().min(1),
  distance: z.number(),
  image_src: z.string().nullable().optional().default(null),
  image_alt: z.string().nullable().optional().default(null),
});
export type Task1CitationResponse = z.infer<typeof Task1CitationResponseSchema>;

export const Task1RetrievalRelevanceSchema = z.object({
  best_distance: z.number().nullable().optional().default(null),
  retrieved_chunks: z.number().int().nonnegative(),
  retrieval_ms: z.number().nonnegative(),
  embedding_model: z.string().min(1),
});
export type Task1RetrievalRelevance = z.infer<typeof Task1RetrievalRelevanceSchema>;

export const Task1AskResponseSchema = z.object({
  question: z.string(),
  answer: z.string(),
  abstained: z.boolean(),
  abstention_reason: z.string().nullable().optional().default(null),
  answer_confidence: z.enum(["high", "medium", "low", "none"]),
  retrieval_relevance: Task1RetrievalRelevanceSchema,
  citations: z.array(Task1CitationResponseSchema),
  model_name: z.string().min(1),
  generation_ms: z.number().nonnegative(),
  input_tokens: z.number().int().nullable().optional().default(null),
  output_tokens: z.number().int().nullable().optional().default(null),
});
export type Task1AskResponse = z.infer<typeof Task1AskResponseSchema>;

export interface HealthCheckOutcome {
  reachable: boolean;
  healthy: boolean;
  httpStatus: number | null;
  details: Task1HealthResponse | null;
  errorMessage: string | null;
}

export interface AskOutcome {
  lookup: KnowledgeLookupResult;
  requiresHumanEscalation: boolean;
  attempts: number;
  httpStatus: number | null;
  rawModelName: string | null;
}

export function mapTask1Citation(raw: Task1CitationResponse): KnowledgeCitation {
  return {
    articleId: raw.article_id ?? null,
    title: raw.title ?? null,
    sectionHeading: raw.section_heading ?? null,
    sourceUrl: raw.source_url,
    chunkKind: raw.chunk_kind,
    distance: raw.distance,
    imageSrc: raw.image_src ?? null,
    imageAlt: raw.image_alt ?? null,
  };
}
