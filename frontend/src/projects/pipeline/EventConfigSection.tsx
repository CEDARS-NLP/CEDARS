import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Plus,
  Trash2,
  Pencil,
  X,
  Lock,
  Sparkles,
  Loader2,
  Tag,
  Code,
  ShieldOff,
} from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import type { EventConfig } from "@/projects/types";

const PROVIDERS = [
  { value: "ollama", label: "Ollama (local)" },
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "bedrock", label: "AWS Bedrock" },
  { value: "google", label: "Google Gemini" },
  { value: "vllm", label: "vLLM" },
];

const LOCAL_PROVIDERS = new Set(["ollama", "vllm", "lmstudio"]);

interface FormState {
  name: string;
  description: string;
  include_criteria: string;
  exclude_criteria: string;
  llm_provider: string;
  llm_model: string;
  llm_api_base: string;
}

const EMPTY_FORM: FormState = {
  name: "",
  description: "",
  include_criteria: "",
  exclude_criteria: "",
  llm_provider: "ollama",
  llm_model: "llama3",
  llm_api_base: "http://localhost:11434",
};

function formFromConfig(cfg: EventConfig): FormState {
  return {
    name: cfg.name,
    description: cfg.description,
    include_criteria: cfg.include_criteria,
    exclude_criteria: cfg.exclude_criteria,
    llm_provider: cfg.llm_provider,
    llm_model: cfg.llm_model,
    llm_api_base: cfg.llm_api_base || "",
  };
}

export default function EventConfigSection({
  projectId,
  selectedConfigId,
  onSelectConfig,
}: {
  projectId: string;
  selectedConfigId: string | null;
  onSelectConfig: (id: string | null) => void;
}) {
  const queryClient = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>({ ...EMPTY_FORM });
  const [commitThreshold, setCommitThreshold] = useState<string>("");
  const [showCommitFor, setShowCommitFor] = useState<string | null>(null);

  const { data: configs, isLoading } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () => api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const createMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api.post<EventConfig>(`/projects/${projectId}/pipeline/events`, payload),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
      setShowForm(false);
      setForm({ ...EMPTY_FORM });
      onSelectConfig(created.id);
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Record<string, unknown> }) =>
      api.put<EventConfig>(`/projects/${projectId}/pipeline/events/${id}`, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
      setEditingId(null);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) =>
      api.delete(`/projects/${projectId}/pipeline/events/${id}`),
    onSuccess: (_data, deletedId) => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
      if (selectedConfigId === deletedId) onSelectConfig(null);
    },
  });

  const generateMutation = useMutation({
    mutationFn: (id: string) =>
      api.post<EventConfig>(`/projects/${projectId}/pipeline/events/${id}/generate-patterns`, {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
    },
  });

  const commitMutation = useMutation({
    mutationFn: ({ id, threshold }: { id: string; threshold?: number }) => {
      const url = `/projects/${projectId}/pipeline/events/${id}/commit`;
      // If threshold provided, update first then commit
      if (threshold != null) {
        return api
          .put<EventConfig>(`/projects/${projectId}/pipeline/events/${id}`, {
            confidence_threshold: threshold,
          })
          .then(() => api.post<EventConfig>(url, {}));
      }
      return api.post<EventConfig>(url, {});
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
      setShowCommitFor(null);
      setCommitThreshold("");
    },
  });

  const handleSubmit = () => {
    const payload: Record<string, unknown> = {
      name: form.name,
      description: form.description,
      include_criteria: form.include_criteria,
      exclude_criteria: form.exclude_criteria,
      search_patterns: { keywords: [], regex_patterns: [], exclusion_patterns: [] },
      llm_provider: form.llm_provider,
      llm_model: form.llm_model,
      llm_api_base: form.llm_api_base || null,
    };

    if (editingId) {
      updateMutation.mutate({ id: editingId, payload });
    } else {
      createMutation.mutate(payload);
    }
  };

  const startEdit = (cfg: EventConfig) => {
    setEditingId(cfg.id);
    setForm(formFromConfig(cfg));
    setShowForm(false);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setForm({ ...EMPTY_FORM });
  };

  const updateField = (updates: Partial<FormState>) =>
    setForm((prev) => ({ ...prev, ...updates }));

  const renderFormFields = () => (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label>Name</Label>
          <Input
            placeholder="e.g. Myocardial Infarction"
            value={form.name}
            onChange={(e) => updateField({ name: e.target.value })}
          />
        </div>
        <div className="space-y-2">
          <Label>Description</Label>
          <Input
            placeholder="Brief description of the clinical event"
            value={form.description}
            onChange={(e) => updateField({ description: e.target.value })}
          />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label>Include Criteria</Label>
          <textarea
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring min-h-[80px]"
            placeholder="Criteria for positive classification..."
            value={form.include_criteria}
            onChange={(e) => updateField({ include_criteria: e.target.value })}
          />
        </div>
        <div className="space-y-2">
          <Label>Exclude Criteria</Label>
          <textarea
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring min-h-[80px]"
            placeholder="Criteria for exclusion..."
            value={form.exclude_criteria}
            onChange={(e) => updateField({ exclude_criteria: e.target.value })}
          />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="space-y-2">
          <Label>LLM Provider</Label>
          <select
            value={form.llm_provider}
            onChange={(e) => {
              const p = e.target.value;
              let apiBase = form.llm_api_base;
              if (p === "ollama") apiBase = "http://localhost:11434";
              else if (p === "vllm") apiBase = "http://localhost:8000/v1";
              else apiBase = "";
              updateField({ llm_provider: p, llm_api_base: apiBase });
            }}
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          >
            {PROVIDERS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-2">
          <Label>Model</Label>
          <Input
            placeholder="e.g. llama3"
            value={form.llm_model}
            onChange={(e) => updateField({ llm_model: e.target.value })}
          />
        </div>
        {LOCAL_PROVIDERS.has(form.llm_provider) && (
          <div className="space-y-2">
            <Label>API Base URL</Label>
            <Input
              placeholder="http://localhost:11434"
              value={form.llm_api_base}
              onChange={(e) => updateField({ llm_api_base: e.target.value })}
            />
          </div>
        )}
      </div>
    </div>
  );

  const renderPatterns = (cfg: EventConfig) => {
    const patterns = cfg.search_patterns;
    const hasPatterns =
      patterns.keywords.length > 0 ||
      patterns.regex_patterns.length > 0 ||
      patterns.exclusion_patterns.length > 0;

    if (!hasPatterns) {
      return (
        <p className="text-xs text-muted-foreground italic">
          No search patterns yet — generate them with the button above.
        </p>
      );
    }

    return (
      <div className="space-y-2">
        {patterns.keywords.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <Tag className="h-3 w-3 text-muted-foreground" />
            {patterns.keywords.map((kw) => (
              <Badge key={kw} variant="secondary" className="text-xs">
                {kw}
              </Badge>
            ))}
          </div>
        )}
        {patterns.regex_patterns.length > 0 && (
          <div className="space-y-1">
            <span className="flex items-center gap-1 text-xs text-muted-foreground">
              <Code className="h-3 w-3" /> Regex
            </span>
            {patterns.regex_patterns.map((rx, i) => (
              <code
                key={i}
                className="block rounded bg-muted px-2 py-0.5 text-xs font-mono"
              >
                {rx}
              </code>
            ))}
          </div>
        )}
        {patterns.exclusion_patterns.length > 0 && (
          <div className="space-y-1">
            <span className="flex items-center gap-1 text-xs text-muted-foreground">
              <ShieldOff className="h-3 w-3" /> Exclusions
            </span>
            {patterns.exclusion_patterns.map((ex, i) => (
              <code
                key={i}
                className="block rounded bg-muted px-2 py-0.5 text-xs font-mono"
              >
                {ex}
              </code>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-2 text-base">
            <Sparkles className="h-4 w-4" />
            Event Configurations
            {configs && (
              <span className="text-sm font-normal text-muted-foreground">
                ({configs.length})
              </span>
            )}
          </CardTitle>
          {!showForm && !editingId && (
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5"
              onClick={() => {
                setShowForm(true);
                setForm({ ...EMPTY_FORM });
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              New Event Config
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* Create form */}
        {showForm && (
          <div className="rounded-lg border border-border p-4 space-y-4">
            <p className="text-sm font-medium">New Event Configuration</p>
            {renderFormFields()}
            <div className="flex gap-2">
              <Button
                size="sm"
                onClick={handleSubmit}
                disabled={
                  createMutation.isPending || !form.name || !form.description
                }
              >
                {createMutation.isPending ? "Creating..." : "Create"}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setShowForm(false);
                  setForm({ ...EMPTY_FORM });
                }}
              >
                Cancel
              </Button>
            </div>
            {createMutation.isError && (
              <p className="text-xs text-destructive" role="alert">
                {(createMutation.error as Error).message}
              </p>
            )}
          </div>
        )}

        {/* Loading */}
        {isLoading && (
          <p className="text-sm text-muted-foreground">Loading configurations...</p>
        )}

        {/* Config list */}
        {configs && configs.length === 0 && !showForm && (
          <p className="text-sm text-muted-foreground">
            No event configurations yet. Create one to define what clinical events to detect.
          </p>
        )}

        {configs?.map((cfg) => {
          const isEditing = editingId === cfg.id;
          const isSelected = selectedConfigId === cfg.id;

          return (
            <div
              key={cfg.id}
              className={`rounded-lg border p-4 space-y-3 cursor-pointer transition-colors ${
                isSelected
                  ? "border-accent bg-accent/5"
                  : "border-border hover:border-muted-foreground/30"
              }`}
              onClick={() => {
                if (!isEditing) onSelectConfig(cfg.id);
              }}
            >
              {/* Header row */}
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-sm">{cfg.name}</span>
                  {cfg.is_committed ? (
                    <Badge
                      variant="secondary"
                      className="gap-1 text-xs bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300"
                    >
                      <Lock className="h-3 w-3" />
                      Committed
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="text-xs">
                      Draft
                    </Badge>
                  )}
                  <span className="text-xs text-muted-foreground">
                    {cfg.llm_provider}/{cfg.llm_model}
                  </span>
                </div>
                {!cfg.is_committed && !isEditing && (
                  <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 w-7 p-0"
                      onClick={() => startEdit(cfg)}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                      onClick={() => deleteMutation.mutate(cfg.id)}
                      disabled={deleteMutation.isPending}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                )}
              </div>

              {/* Description */}
              <p className="text-xs text-muted-foreground">{cfg.description}</p>

              {/* Criteria */}
              {(cfg.include_criteria || cfg.exclude_criteria) && (
                <div className="grid gap-2 sm:grid-cols-2 text-xs">
                  {cfg.include_criteria && (
                    <div>
                      <span className="font-medium text-emerald-600 dark:text-emerald-400">
                        Include:
                      </span>{" "}
                      {cfg.include_criteria}
                    </div>
                  )}
                  {cfg.exclude_criteria && (
                    <div>
                      <span className="font-medium text-red-600 dark:text-red-400">
                        Exclude:
                      </span>{" "}
                      {cfg.exclude_criteria}
                    </div>
                  )}
                </div>
              )}

              {/* Search patterns */}
              {renderPatterns(cfg)}

              {/* Action buttons for draft configs */}
              {!cfg.is_committed && !isEditing && (
                <div
                  className="flex items-center gap-2 pt-1"
                  onClick={(e) => e.stopPropagation()}
                >
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    onClick={() => generateMutation.mutate(cfg.id)}
                    disabled={generateMutation.isPending}
                  >
                    {generateMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    {generateMutation.isPending
                      ? "Generating..."
                      : "Generate Patterns"}
                  </Button>

                  {showCommitFor === cfg.id ? (
                    <div className="flex items-center gap-2">
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.05}
                        placeholder="Threshold (0-1)"
                        value={commitThreshold}
                        onChange={(e) => setCommitThreshold(e.target.value)}
                        className="w-36 h-8 text-xs"
                      />
                      <Button
                        size="sm"
                        onClick={() =>
                          commitMutation.mutate({
                            id: cfg.id,
                            threshold: commitThreshold
                              ? parseFloat(commitThreshold)
                              : undefined,
                          })
                        }
                        disabled={commitMutation.isPending}
                      >
                        {commitMutation.isPending ? "Committing..." : "Confirm"}
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 w-7 p-0"
                        onClick={() => {
                          setShowCommitFor(null);
                          setCommitThreshold("");
                        }}
                      >
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      className="gap-1.5"
                      onClick={() => setShowCommitFor(cfg.id)}
                    >
                      <Lock className="h-3.5 w-3.5" />
                      Commit
                    </Button>
                  )}
                </div>
              )}

              {/* Threshold display for committed configs */}
              {cfg.is_committed && cfg.confidence_threshold != null && (
                <p className="text-xs text-muted-foreground">
                  Confidence threshold: <strong>{cfg.confidence_threshold}</strong>
                </p>
              )}

              {/* Edit form (inline) */}
              {isEditing && (
                <div
                  className="border-t border-border pt-4 space-y-4"
                  onClick={(e) => e.stopPropagation()}
                >
                  {renderFormFields()}
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      onClick={handleSubmit}
                      disabled={
                        updateMutation.isPending || !form.name || !form.description
                      }
                    >
                      {updateMutation.isPending ? "Saving..." : "Save"}
                    </Button>
                    <Button variant="ghost" size="sm" onClick={cancelEdit}>
                      Cancel
                    </Button>
                  </div>
                  {updateMutation.isError && (
                    <p className="text-xs text-destructive" role="alert">
                      {(updateMutation.error as Error).message}
                    </p>
                  )}
                </div>
              )}
            </div>
          );
        })}

        {generateMutation.isError && (
          <p className="text-xs text-destructive" role="alert">
            Pattern generation failed: {(generateMutation.error as Error).message}
          </p>
        )}
        {commitMutation.isError && (
          <p className="text-xs text-destructive" role="alert">
            Commit failed: {(commitMutation.error as Error).message}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
