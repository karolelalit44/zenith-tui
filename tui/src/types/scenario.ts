export interface ThinkingThought {
  text: string;
  delay?: number;
}

export interface ThinkingEvent {
  kind: 'thinking';
  id: string;
  thoughts: string[] | ThinkingThought[];
  duration: number;

  partial?: boolean;
}

export interface ErrorEvent {
  kind: 'error';
  id: string;
  message: string;
  code?: string;
  recoverable?: boolean;
  provider?: string;
  action?: string;
  hint?: string;
}

export interface WarningEvent {
  kind: 'warning';
  id: string;
  message: string;
  code?: string;
}

export interface PermissionRequestEvent {
  kind: 'permission_request';
  id: string;
  requestId: string;
  sessionId: string;
  tool: string;
  params: Record<string, unknown>;
}

export interface TokenInfo {
  used: number;
  remaining: number;
  total: number;
  percent: number;

  estimated?: boolean;

  windowEstimated?: boolean;

  runTotal?: number;
  runPrompt?: number;
  runCompletion?: number;
}

export interface SuccessEvent {
  kind: 'success';
  id: string;
  message: string;
  iterations?: number;
  tokenInfo?: TokenInfo;
  elapsedMs?: number;
  completed?: boolean;
  finishReason?: string;
  truncated?: boolean;
  manifest?: TurnManifestEvent;
}

export interface MessageEvent {
  kind: 'message';
  id: string;
  text: string;
  partial?: boolean;
  iteration?: number;
}

export interface ToolCallEvent {
  kind: 'tool_call';
  id: string;
  tool: string;
  params: Record<string, unknown>;
  text?: string;
}

export interface ToolResultEvent {
  kind: 'tool_result';
  id: string;
  tool: string;
  success: boolean;
  output: string;
  error: string;
  truncated?: boolean;
  metadata: Record<string, unknown>;
}

export interface ToolStepEvent {
  kind: 'tool_step';
  id: string;
  tool: string;
  params: Record<string, unknown>;
  success: boolean;
  output: string;
  error: string;
  truncated?: boolean;
  metadata: Record<string, unknown>;
  text?: string;
  pending: boolean;
  duration?: number;
}

export interface ProgressEvent {
  kind: 'progress';
  id: string;
  label: string;
  steps: { label: string; status: 'pending' | 'active' | 'done' | 'error' }[];
  percent?: number;
  iteration?: number;
}

export interface PlanReadyEvent {
  kind: 'plan_ready';
  id: string;
  plan: string;
  sessionId: string;
}

export type CompactionTrigger = 'automatic' | 'manual';
export type CompactionStatus =
  | 'started'
  | 'preserving'
  | 'compacting'
  | 'verifying'
  | 'completed'
  | 'failed'
  | 'skipped';

export interface ContextCompactedEvent {
  kind: 'context_compacted';
  id: string;
  message: string;
  tool?: string;
  tokensSaved?: number;
}

export interface ContextCompactionStartedEvent {
  kind: 'context_compaction_started';
  id: string;
  message: string;
  used?: number;
  total?: number;

  trigger?: CompactionTrigger;
  status?: CompactionStatus;
}

export interface ContextCompactionEndedEvent {
  kind: 'context_compaction_ended';
  id: string;
  message: string;
  tokensSaved?: number;
  summaryChars?: number;
  used?: number;
  total?: number;
  preserved?: ContextPreservation;
  failed?: boolean;

  summary?: string;

  trigger?: CompactionTrigger;
  status?: CompactionStatus;
}

export interface ContextCompactionPhaseEvent {
  kind: 'context_compaction_phase';
  id: string;
  phase: CompactionPhase;
  label?: string;
  beforeTokens?: number;
  afterTokens?: number;

  trigger?: CompactionTrigger;
}

export type CompactionPhase = 'preparing' | 'preserving' | 'compacting' | 'verifying' | 'ready' | 'failed';

export interface ContextPreservation {
  requirements?: number;
  decisions?: number;
  openTasks?: number;
  findings?: number;
  artifacts?: number;
  agents?: number;
  compressedDiscussions?: number;
  redundantExchanges?: number;
  obsoleteStates?: number;
}

export interface ContextCompactionFlowEvent {
  kind: 'context_compaction_flow';
  id: string;
  phase: CompactionPhase;
  beforeTokens?: number;
  afterTokens?: number;
  totalTokens?: number;
  tokensSaved?: number;
  summaryChars?: number;
  preserved?: ContextPreservation;

  notes?: string[];

  summary?: string;
  failed?: boolean;

  trigger?: CompactionTrigger;
  status?: CompactionStatus;
}

export interface TurnManifestEvent {
  kind: 'turn_manifest';
  id: string;
  created: string[];
  modified: string[];
  remaining: string[];
  completed: boolean;
  stalled: boolean;

  answered?: boolean;
  files: { path: string; exists: boolean; size: number }[];
}

export type CrewmateStatus =
  | 'spawned'
  | 'assigned'
  | 'working'
  | 'completed'
  | 'needs_review'
  | 'failed'
  | 'reassigned'
  | 'returning'
  | 'reviewed'
  | 'retired';

export interface CrewmateAgent {
  id: string;
  name: string;
  role: string;
  task: string;
  activity?: string;
  status: CrewmateStatus;
  progress?: number;
  resultSummary?: string;
  error?: string;
}

export type PlanItemStatus = 'queued' | 'in_progress' | 'completed' | 'needs_review' | 'failed' | 'reassigned';

export interface PlanItem {
  id: string;
  title: string;
  assignedCrewmate?: string;
  status: PlanItemStatus;
  details?: string;
}

export interface TimelineEntry {
  timestamp: string;
  message: string;
  type?: 'info' | 'success' | 'warning' | 'error' | 'reassign';
}

export interface CaptainOrchestrationEvent {
  kind: 'captain_orchestration';
  id: string;
  stage: 'thinking' | 'planning' | 'delegating' | 'working' | 'reviewing' | 'reassigning' | 'synthesizing' | 'complete';
  captainMessage: string;
  plan?: PlanItem[];
  crewmates?: CrewmateAgent[];
  timeline?: TimelineEntry[];
  activeStep?: string;
}

export interface CrewmateSpawnedEvent {
  kind: 'crewmate_spawned';
  id: string;
  crewmateId: string;
  name: string;
  role: string;
  taskId: string;
  capability: string;
  parentSessionId?: string;
  model?: string;
}

export interface CrewmateStatusEvent {
  kind: 'crewmate_status';
  id: string;
  crewmateId: string;
  status: string;
  activity?: string;
  progress?: number;
}

export interface CrewmateCompleteEvent {
  kind: 'crewmate_complete';
  id: string;
  crewmateId: string;
  taskId: string;
  resultSummary?: string;
  status?: string;
}

export interface CrewmateFailedEvent {
  kind: 'crewmate_failed';
  id: string;
  crewmateId: string;
  taskId: string;
  error?: string;
}

export type TodoStatus = 'todo' | 'in_progress' | 'blocked' | 'done' | 'cancelled';

export type TodoPriority = 'low' | 'medium' | 'high' | 'urgent';

export interface SubtaskItem {
  id: string;
  title: string;
  status: TodoStatus;
  assignee?: string;
  note?: string;
}

export interface TodoItem {
  id: string;
  title: string;
  status: TodoStatus;
  priority: TodoPriority;
  assignee?: string;
  labels?: string[];
  dueDate?: string;
  createdAt: number;
  updatedAt: number;
  subtasks: SubtaskItem[];
  notes?: string;
  depends_on?: string[];
}

export type TodoBoardAction = 'created' | 'updated' | 'completed' | 'cancelled' | 'snapshot';

export interface TodoBoardChange {
  itemId: string;
  field: string;
  from?: unknown;
  to?: unknown;
}

export interface TodoBoardEvent {
  kind: 'todo_board';
  id: string;
  action: TodoBoardAction;
  board: TodoItem[];
  change?: TodoBoardChange;
  message?: string;
}

export interface SessionInfoEvent {
  kind:
    | 'session_created'
    | 'session_resumed'
    | 'session_state_changed'
    | 'session_paused'
    | 'session_duplicated'
    | 'session_archived'
    | 'session_deleted'
    | 'session_restored'
    | 'session_renamed'
    | 'session_error'
    | 'session_status';
  id: string;
  sessionId?: string;

  message: string;
  fromState?: string;
  toState?: string;
  reason?: string;
  title?: string;
  error?: string;

  originalId?: string;

  status?: string;
}

export interface ContextUpdatedEvent {
  kind: 'context_updated';
  id: string;
  sessionId?: string;
  used: number;
  total: number;
  percent: number;
}

export interface TokenUsageRecordedEvent {
  kind: 'token_usage_recorded';
  id: string;
  sessionId?: string;
  totalTokens: number;
  totalCost?: number;
  addedTokens?: number;
  addedCost?: number;
}

export interface RunStateSnapshot {
  status?: string;
  mode?: string;
  objective?: string;
  findings?: string[];
  startedAt?: number;
  updatedAt?: number;
  final?: {
    kind?: string;
    message?: string;
    code?: unknown;
  };
  manifest?: {
    created?: string[];
    modified?: string[];
    remaining?: string[];
    completed?: boolean;
    stalled?: boolean;
  };
  todo?: {
    id: string;
    title: string;
    status: TodoStatus;
    priority?: string;
  }[];
  progress?: {
    label: string;
    seq?: number;
    ts?: number;
  }[];
}

export interface SessionSummarizedEvent {
  kind: 'session_summarized';
  id: string;
  sessionId?: string;

  summary?: string;

  findings?: string[];
  runState?: RunStateSnapshot;
}

export type ScenarioEvent =
  | ThinkingEvent
  | MessageEvent
  | ToolCallEvent
  | ToolResultEvent
  | ToolStepEvent
  | ErrorEvent
  | WarningEvent
  | PermissionRequestEvent
  | SuccessEvent
  | ProgressEvent
  | PlanReadyEvent
  | ContextCompactedEvent
  | ContextCompactionStartedEvent
  | ContextCompactionEndedEvent
  | ContextCompactionPhaseEvent
  | ContextCompactionFlowEvent
  | TurnManifestEvent
  | CaptainOrchestrationEvent
  | CrewmateSpawnedEvent
  | CrewmateStatusEvent
  | CrewmateCompleteEvent
  | CrewmateFailedEvent
  | TodoBoardEvent
  | SessionInfoEvent
  | SessionSummarizedEvent
  | ContextUpdatedEvent
  | TokenUsageRecordedEvent;

export type ScenarioMode = 'plan' | 'build';

export interface Scenario {
  id: string;
  mode: ScenarioMode;
  prompt: string;
  events: ScenarioEvent[];
  sessionId?: string;
}

export interface FileAttachment {
  path: string;
  name: string;
  mimeType: string;
  size: number;

  kind?: 'file' | 'folder';
}

export type ScenarioListener = (event: ScenarioEvent, index: number) => void;

export interface ScenarioRunner {
  abort: () => void;
}

export interface ScenarioProvider {
  readonly name: string;
  resolve(prompt: string, mode: ScenarioMode): Scenario;
  execute(scenario: Scenario, onEvent: ScenarioListener, onComplete: () => void): ScenarioRunner;
}
