/** Shared queries and cache keys for reference data and recruitment records. */
import { useQuery } from "@tanstack/react-query";
import { api, type Schemas } from "./client";

export const keys = {
  domains: ["taxonomy", "domains"] as const,
  skills: (q: string) => ["taxonomy", "skills", q] as const,
  clients: (params: string) => ["clients", "list", params] as const,
  client: (id: string) => ["clients", "detail", id] as const,
  requirements: (params: string) => ["requirements", "list", params] as const,
  requirement: (id: string) => ["requirements", "detail", id] as const,
  history: (id: string) => ["requirements", "history", id] as const,
  assignable: ["requirements", "assignable-users"] as const,
};

export type Domain = Schemas["DomainOut"];
export type Skill = Schemas["SkillOut"];
export type ClientSummary = Schemas["ClientSummaryOut"];
export type ClientDetail = Schemas["ClientOut"];
export type Requirement = Schemas["RequirementOut"];
export type RequirementSummary = Schemas["RequirementSummaryOut"];

export function useDomains() {
  return useQuery({
    queryKey: keys.domains,
    queryFn: () => api<Domain[]>("GET", "/taxonomy/domains"),
    staleTime: 10 * 60_000,
  });
}

export function useSkillSearch(q: string) {
  return useQuery({
    queryKey: keys.skills(q),
    queryFn: () => api<Skill[]>("GET", `/taxonomy/skills?${new URLSearchParams({ q, limit: "30" })}`),
    staleTime: 5 * 60_000,
    placeholderData: (prev) => prev,
  });
}

export function useClientOptions() {
  return useQuery({
    queryKey: keys.clients("status=active"),
    queryFn: () => api<ClientSummary[]>("GET", "/clients?status=active"),
    staleTime: 60_000,
  });
}

export type Candidate = Schemas["CandidateOut"];
export type CandidateSummary = Schemas["CandidateSummaryOut"];
export type Application = Schemas["ApplicationOut"];
export type PipelineStage = Schemas["PipelineStageOut"];

export const candidateKeys = {
  all: ["candidates"] as const,
  list: (params: string) => ["candidates", "list", params] as const,
  detail: (id: string) => ["candidates", "detail", id] as const,
  part: (id: string, part: string) => ["candidates", "detail", id, part] as const,
  pipeline: (requirementId: string) => ["requirements", "pipeline", requirementId] as const,
};

export function useStages() {
  return useQuery({
    queryKey: ["pipeline", "stages"],
    queryFn: () => api<PipelineStage[]>("GET", "/pipeline/stages"),
    staleTime: 10 * 60_000,
  });
}
