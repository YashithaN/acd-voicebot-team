import type {
  AudioDeviceInfo,
  ContextSource,
  PendingApproval,
  TranscriptEvent,
  WorkflowStep,
} from '../types';

export const MOCK_DEVICES: AudioDeviceInfo[] = [
  { id: 'mock-mic-1', name: 'Mock Microphone', isMock: true },
  { id: 'mock-headset-2', name: 'Mock Studio Headset (16kHz PCM)', isMock: true },
];

export const INITIAL_CONTEXT_SOURCES: ContextSource[] = [
  {
    id: 'ctx-syllabus',
    title: 'CS-402 Artificial Intelligence Syllabus',
    type: 'course_syllabus',
    excerpt:
      'Module 3 covers speech recognition pipelines, acoustic framing (16kHz mono PCM), and bounded streaming buffers.',
    active: true,
    lastUpdatedMs: 1700000000000,
  },
  {
    id: 'ctx-notes',
    title: 'Week 3 Lecture Notes — STT & Confidence Scoring',
    type: 'lecture_notes',
    excerpt:
      'Interim hypotheses may update before finalization. Final segments retain calibrated confidence scores.',
    active: true,
    lastUpdatedMs: 1700000120000,
  },
  {
    id: 'ctx-calendar',
    title: 'Academic Calendar — Lab Deadlines',
    type: 'academic_calendar',
    excerpt: 'Voicebot integration review milestone scheduled for Friday 16:00 IST.',
    active: false,
    lastUpdatedMs: 1700000240000,
  },
];

export const SCREEN_CONTEXT_SOURCE: ContextSource = {
  id: 'ctx-screen-capture',
  title: 'Active Screen Context (Opt-In Only)',
  type: 'screen_capture',
  excerpt:
    'Visible slide deck: "SpeechToTextOrchestrator — Retry, Timeout & Idempotent Chunk Processing".',
  active: true,
  requiresConsent: true,
  lastUpdatedMs: 1700000300000,
};

/**
 * Deterministic transcript fixtures aligned with Python `FakeTranscriber` phrases
 * and `TranscriptSegment` / `TranscriptEvent` contracts (`en-IN` default).
 */
export const MOCK_TRANSCRIPT_STREAM_EVENTS: TranscriptEvent[] = [
  {
    event_id: 'evt-001',
    event_type: 'transcript',
    timestamp_ms: 800,
    segment: {
      segment_id: 'seg-chunk-001',
      chunk_id: 'chunk-001',
      sequence_number: 0,
      start_ms: 0,
      end_ms: 800,
      text: 'Hello, welcome to Academia AI',
      confidence: 0.95,
      is_final: true,
      language: 'en-IN',
    },
  },
  {
    event_id: 'evt-002-interim',
    event_type: 'transcript',
    timestamp_ms: 1400,
    segment: {
      segment_id: 'seg-chunk-002-interim',
      chunk_id: 'chunk-002',
      sequence_number: 1,
      start_ms: 800,
      end_ms: 1600,
      text: 'Today we are learning about artificial...',
      confidence: 0.72,
      is_final: false,
      language: 'en-IN',
    },
  },
  {
    event_id: 'evt-002-final',
    event_type: 'transcript',
    timestamp_ms: 1650,
    segment: {
      segment_id: 'seg-chunk-002',
      chunk_id: 'chunk-002',
      sequence_number: 1,
      start_ms: 800,
      end_ms: 1600,
      text: 'Today we are learning about artificial intelligence',
      confidence: 0.94,
      is_final: true,
      language: 'en-IN',
    },
  },
  {
    event_id: 'evt-003',
    event_type: 'transcript',
    timestamp_ms: 2450,
    segment: {
      segment_id: 'seg-chunk-003',
      chunk_id: 'chunk-003',
      sequence_number: 2,
      start_ms: 1600,
      end_ms: 2400,
      text: 'Speech recognition converts audio into text',
      confidence: 0.91,
      is_final: true,
      language: 'en-IN',
    },
  },
  {
    event_id: 'evt-004',
    event_type: 'transcript',
    timestamp_ms: 3250,
    segment: {
      segment_id: 'seg-chunk-004',
      chunk_id: 'chunk-004',
      sequence_number: 3,
      start_ms: 2400,
      end_ms: 3200,
      text: 'Schedule a study reminder for Friday lab review',
      confidence: 0.89,
      is_final: true,
      language: 'en-IN',
    },
  },
];

export const INITIAL_WORKFLOW_STEPS: WorkflowStep[] = [
  {
    id: 'step-capture',
    title: 'Audio Capture & Framing',
    description: 'Verify microphone permission and stream 16kHz mono PCM chunks.',
    status: 'pending',
    updatedAtMs: 0,
  },
  {
    id: 'step-transcribe',
    title: 'Speech-to-Text Recognition',
    description: 'Stream interim hypotheses and finalize en-IN transcript segments.',
    status: 'pending',
    updatedAtMs: 0,
  },
  {
    id: 'step-intent',
    title: 'Academic Context Grounding',
    description: 'Match spoken request against enabled course context sources.',
    status: 'pending',
    updatedAtMs: 0,
  },
  {
    id: 'step-approval',
    title: 'User Approval Gate',
    description: 'Explicit confirmation required before executing external calendar action.',
    status: 'pending',
    updatedAtMs: 0,
  },
  {
    id: 'step-complete',
    title: 'Action Execution',
    description: 'Apply approved action or safely cancel if rejected.',
    status: 'pending',
    updatedAtMs: 0,
  },
];

export function createMockApprovalRequest(highRisk = false): PendingApproval {
  if (highRisk) {
    return {
      approvalId: 'apr-calendar-overwrite-002',
      actionName: 'Update Shared Course Submission Deadline',
      summary:
        'Modify the Friday lab submission reminder and notify enrolled CS-402 lab section peers.',
      targetResource: 'Academic Calendar -> CS-402 Lab Section B (Shared)',
      riskLevel: 'high',
      riskReasons: [
        'Sends notifications to 42 enrolled peers in your lab group.',
        'Overwrites an existing scheduled lab milestone timestamp.',
        'Cannot be automatically recalled after broadcast notifications are sent.',
      ],
      reversible: false,
      expiresAtMs: Date.now() + 120_000,
      status: 'pending',
    };
  }

  return {
    approvalId: 'apr-study-reminder-001',
    actionName: 'Create Personal Study Reminder',
    summary:
      'Add a Friday 16:00 IST study reminder for the CS-402 Voicebot integration review.',
    targetResource: 'Personal Academic Planner -> Reminders',
    riskLevel: 'medium',
    riskReasons: [
      'Writes a new scheduled reminder entry to your personal planner.',
      'Uses spoken transcript content from the active session.',
    ],
    reversible: true,
    expiresAtMs: Date.now() + 120_000,
    status: 'pending',
  };
}
