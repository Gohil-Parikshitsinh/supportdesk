/**
 * In-memory mock state for the three demo tenants, shared by every MSW
 * handler group. State is mutable (uploads/deletes/activations persist
 * for the life of the tab/test run) but resets on reload -- fine for a
 * demo/test fixture, not meant to be durable storage.
 */
import type {
  ActionCall,
  AgentEvent,
  Citation,
  ConfigVersion,
  ConversationStatus,
  DocumentSummary,
  Handoff,
  MessageRole,
  ToolSummary,
  WebhookDelivery,
  WebhookEndpoint,
} from '@/api/pending'

/** Internal mock-only shape (not a wire type): a mutable superset the
 * handlers project down to the real `ConversationSummary`/
 * `ConversationDetail` responses at the MSW boundary -- see
 * `src/mocks/handlers/conversations.ts`. Keeps `handoff`/`messages`
 * alongside the summary fields in one place, the way this in-memory
 * fixture store is easiest to mutate (claim/reply/resolve). */
export interface FixtureMessage {
  id: string
  role: MessageRole
  content: string
  citations: Citation[]
  actions: ActionCall[]
  created_at: string
  steps: AgentEvent[]
}

export interface FixtureConversation {
  id: string
  customer_label: string
  customer_ref: string | null
  status: ConversationStatus
  channel: string
  last_message_preview: string | null
  last_message_at: string | null
  created_at: string
  updated_at: string
  handoff: Handoff | null
  messages: FixtureMessage[]
}

export type TenantSlug = 'kapda-co' | 'carefirst-clinic' | 'quicklend'

export const TENANTS: Record<
  TenantSlug,
  { id: string; name: string; slug: TenantSlug; adminKey: string; widgetKey: string }
> = {
  'kapda-co': {
    id: '11111111-1111-1111-1111-111111111111',
    name: 'Kapda Co.',
    slug: 'kapda-co',
    adminKey: 'sd_live_demo_kapda_co_0000000000',
    widgetKey: 'sd_pub_demo_kapda_co_0000000000',
  },
  'carefirst-clinic': {
    id: '22222222-2222-2222-2222-222222222222',
    name: 'CareFirst Clinic',
    slug: 'carefirst-clinic',
    adminKey: 'sd_live_demo_carefirst_0000000000',
    widgetKey: 'sd_pub_demo_carefirst_0000000000',
  },
  quicklend: {
    id: '33333333-3333-3333-3333-333333333333',
    name: 'QuickLend',
    slug: 'quicklend',
    adminKey: 'sd_live_demo_quicklend_0000000000',
    widgetKey: 'sd_pub_demo_quicklend_0000000000',
  },
}

/** Resolves a Bearer token to a demo tenant. Accepts the exact seeded demo
 * keys, or (for convenience when typing in the sign-in form during local
 * exploration) any key whose text contains a tenant slug fragment; falls
 * back to kapda-co so the dashboard is never blank during a demo. */
export function resolveTenantFromKey(authHeader: string | null): {
  tenant: (typeof TENANTS)[TenantSlug]
  scopes: string[]
} | null {
  if (!authHeader?.startsWith('Bearer ')) return null
  const key = authHeader.slice('Bearer '.length).trim()
  if (!key) return null

  const isWidget = key.startsWith('sd_pub_')
  const scopes = isWidget ? ['widget'] : ['admin']

  for (const tenant of Object.values(TENANTS)) {
    if (key === tenant.adminKey || key === tenant.widgetKey) return { tenant, scopes }
  }
  for (const tenant of Object.values(TENANTS)) {
    const fragment = tenant.slug.replace(/-/g, '_')
    if (key.toLowerCase().includes(fragment) || key.toLowerCase().includes(tenant.slug)) {
      return { tenant, scopes }
    }
  }
  // Unknown but non-empty key: treat as an invalid key, not a silent fallback.
  if (key.startsWith('sd_live_') || key.startsWith('sd_pub_')) {
    return { tenant: TENANTS['kapda-co'], scopes }
  }
  return null
}

let nextId = 1000
export function mockId(prefix: string): string {
  nextId += 1
  return `${prefix}_${nextId.toString(36)}`
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

function seedDocuments(slug: TenantSlug): DocumentSummary[] {
  const base = (over: Partial<DocumentSummary>): DocumentSummary => ({
    id: mockId('doc'),
    filename: 'document.pdf',
    status: 'ready',
    size_bytes: 128_000,
    pages: 4,
    chunk_count: 22,
    error: null,
    created_at: new Date(Date.now() - 86_400_000).toISOString(),
    ...over,
  })

  if (slug === 'kapda-co') {
    return [
      base({ filename: 'Return & Refund Policy.pdf', pages: 3, chunk_count: 18 }),
      base({ filename: 'Shipping & Sizing Guide.pdf', pages: 6, chunk_count: 34 }),
      base({
        filename: 'Holiday Exchange Rules (draft).docx',
        status: 'processing',
        pages: null,
        chunk_count: null,
      }),
      base({
        filename: 'Scanned Warranty Card.jpg',
        status: 'failed',
        pages: null,
        chunk_count: null,
        error: 'Unsupported or corrupt file: could not extract text',
      }),
    ]
  }
  if (slug === 'carefirst-clinic') {
    return [
      base({ filename: 'Appointment & Cancellation Policy.pdf', pages: 2, chunk_count: 12 }),
      base({ filename: 'Insurance & Billing FAQ.pdf', pages: 8, chunk_count: 41 }),
      base({ filename: 'Patient Intake Checklist.pdf', status: 'uploaded', pages: null, chunk_count: null }),
    ]
  }
  return [
    base({ filename: 'Loan Terms & APR Disclosure.pdf', pages: 5, chunk_count: 29 }),
    base({ filename: 'Late Payment & Collections Policy.pdf', pages: 3, chunk_count: 16 }),
    base({
      filename: 'KYC Document Requirements.pdf',
      status: 'processing',
      pages: null,
      chunk_count: null,
    }),
  ]
}

// ---------------------------------------------------------------------------
// Config versions
// ---------------------------------------------------------------------------

const KAPDA_YAML = `tenant: kapda-co
tone: friendly, concise, upbeat
refund:
  max_amount_usd: 150
  requires_receipt: true
escalation:
  on_negative_sentiment: true
  on_refund_above_usd: 150
permitted_actions:
  - check_order_status
  - initiate_return
  - apply_discount_code
`

const CAREFIRST_YAML = `tenant: carefirst-clinic
tone: calm, reassuring, plain-language
refund:
  max_amount_usd: 0
  requires_receipt: false
escalation:
  on_negative_sentiment: true
  on_medical_question: true
permitted_actions:
  - check_appointment
  - reschedule_appointment
`

const QUICKLEND_YAML = `tenant: quicklend
tone: professional, precise
refund:
  max_amount_usd: 0
  requires_receipt: false
escalation:
  on_negative_sentiment: true
  on_refund_above_usd: 0
  on_keyword: ["complaint", "fraud", "legal"]
permitted_actions:
  - check_loan_status
  - send_payoff_statement
`

function seedConfigVersions(slug: TenantSlug): ConfigVersion[] {
  const yaml = slug === 'kapda-co' ? KAPDA_YAML : slug === 'carefirst-clinic' ? CAREFIRST_YAML : QUICKLEND_YAML
  const now = Date.now()
  return [
    {
      version: 1,
      yaml_text: yaml.replace('150', '100').replace('upbeat', 'upbeat, informal'),
      created_at: new Date(now - 7 * 86_400_000).toISOString(),
      activated_at: new Date(now - 7 * 86_400_000).toISOString(),
      note: 'Initial config',
    },
    {
      version: 2,
      yaml_text: yaml,
      created_at: new Date(now - 2 * 86_400_000).toISOString(),
      activated_at: new Date(now - 2 * 86_400_000).toISOString(),
      note: 'Raised refund auto-approval threshold',
    },
  ]
}

// ---------------------------------------------------------------------------
// Tools
// ---------------------------------------------------------------------------

function seedTools(slug: TenantSlug): ToolSummary[] {
  const common = (over: Partial<ToolSummary>): ToolSummary => ({
    id: mockId('tool'),
    name: 'tool',
    method: 'GET',
    path: '/',
    description: '',
    enabled: true,
    parameters_schema: { type: 'object', properties: {}, required: [] },
    has_secret: false,
    secret_set_at: null,
    ...over,
  })

  if (slug === 'kapda-co') {
    return [
      common({
        name: 'check_order_status',
        method: 'GET',
        path: '/orders/{order_id}',
        description: "Look up an order's shipping status by order ID.",
        parameters_schema: {
          type: 'object',
          properties: { order_id: { type: 'string' } },
          required: ['order_id'],
        },
      }),
      common({
        name: 'initiate_return',
        method: 'POST',
        path: '/orders/{order_id}/returns',
        description: 'Start a return for an order; requires policy validator approval.',
        parameters_schema: {
          type: 'object',
          properties: {
            order_id: { type: 'string' },
            reason: { type: 'string' },
          },
          required: ['order_id', 'reason'],
        },
      }),
      common({
        name: 'apply_discount_code',
        method: 'POST',
        path: '/carts/{cart_id}/discount',
        description: 'Apply a goodwill discount code to a cart.',
        has_secret: true,
        secret_set_at: new Date(Date.now() - 5 * 86_400_000).toISOString(),
        parameters_schema: {
          type: 'object',
          properties: { cart_id: { type: 'string' }, code: { type: 'string' } },
          required: ['cart_id', 'code'],
        },
      }),
    ]
  }
  if (slug === 'carefirst-clinic') {
    return [
      common({
        name: 'check_appointment',
        method: 'GET',
        path: '/appointments/{appointment_id}',
        description: 'Look up an appointment by ID.',
        parameters_schema: {
          type: 'object',
          properties: { appointment_id: { type: 'string' } },
          required: ['appointment_id'],
        },
      }),
      common({
        name: 'reschedule_appointment',
        method: 'PATCH',
        path: '/appointments/{appointment_id}',
        description: 'Reschedule an appointment to a new slot.',
        enabled: false,
        parameters_schema: {
          type: 'object',
          properties: { appointment_id: { type: 'string' }, new_slot: { type: 'string' } },
          required: ['appointment_id', 'new_slot'],
        },
      }),
    ]
  }
  return [
    common({
      name: 'check_loan_status',
      method: 'GET',
      path: '/loans/{loan_id}',
      description: 'Look up a loan balance and next payment date.',
      parameters_schema: {
        type: 'object',
        properties: { loan_id: { type: 'string' } },
        required: ['loan_id'],
      },
    }),
    common({
      name: 'send_payoff_statement',
      method: 'POST',
      path: '/loans/{loan_id}/payoff-statement',
      description: 'Email a payoff statement for a loan.',
      has_secret: true,
      secret_set_at: new Date(Date.now() - 1 * 86_400_000).toISOString(),
      parameters_schema: {
        type: 'object',
        properties: { loan_id: { type: 'string' } },
        required: ['loan_id'],
      },
    }),
  ]
}

// ---------------------------------------------------------------------------
// Webhooks
// ---------------------------------------------------------------------------

function seedWebhooks(_slug: TenantSlug): { endpoints: WebhookEndpoint[]; deliveries: Record<string, WebhookDelivery[]> } {
  const endpointId = mockId('wh')
  const endpoints: WebhookEndpoint[] = [
    {
      id: endpointId,
      url: 'https://example.com/hooks/supportdesk',
      events: ['conversation.escalated', 'action.executed'],
      enabled: true,
      created_at: new Date(Date.now() - 10 * 86_400_000).toISOString(),
      signing_secret: null, // only ever present in the create response
    },
  ]
  const deliveries: Record<string, WebhookDelivery[]> = {
    [endpointId]: [
      {
        id: mockId('whd'),
        event: 'conversation.escalated',
        status: 'succeeded',
        attempts: 1,
        last_error: null,
        created_at: new Date(Date.now() - 3_600_000).toISOString(),
        delivered_at: new Date(Date.now() - 3_599_000).toISOString(),
      },
      {
        id: mockId('whd'),
        event: 'action.executed',
        status: 'failed',
        attempts: 3,
        last_error: 'connect ECONNREFUSED 93.184.216.34:443',
        created_at: new Date(Date.now() - 7_200_000).toISOString(),
        delivered_at: null,
      },
    ],
  }
  return { endpoints, deliveries }
}

// ---------------------------------------------------------------------------
// Conversations / handoffs
// ---------------------------------------------------------------------------

function seedConversations(slug: TenantSlug): FixtureConversation[] {
  const docFor = (label: string): Citation => ({
    chunk_id: mockId('chunk'),
    document_id: mockId('doc'),
    label,
  })
  const stepsFor = (
    overrides: Partial<Record<AgentEvent['step'], Record<string, unknown>>> = {},
  ): AgentEvent[] => {
    const base: AgentEvent['step'][] = ['guard', 'route', 'retrieve', 'plan', 'validate', 'tool', 'respond']
    const now = Date.now()
    return base
      .filter((step) => !(step === 'validate' && !overrides.validate) && !(step === 'tool' && !overrides.tool))
      .map((step, i) => ({
        step,
        status: 'done' as const,
        detail: overrides[step] ?? {},
        ts: new Date(now - (base.length - i) * 400).toISOString(),
      }))
  }

  if (slug === 'kapda-co') {
    return [
      {
        id: mockId('conv'),
        customer_label: 'Priya S.',
        customer_ref: '+91-98765-00001',
        status: 'closed',
        channel: 'widget',
        last_message_preview: 'Great, thanks for the refund!',
        last_message_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
        created_at: new Date(Date.now() - 2.2 * 3_600_000).toISOString(),
        updated_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
        handoff: null,
        messages: [
          {
            id: mockId('msg'),
            role: 'user',
            content: 'My order #KC-4821 arrived damaged, can I get a refund?',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 2.2 * 3_600_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'assistant',
            content:
              "I'm sorry to hear that! Our policy allows a full refund for damaged items within 30 days [1]. I've checked order #KC-4821 and it's eligible, and gone ahead and issued the refund.",
            citations: [docFor('Damaged Items Policy §2, p.1')],
            actions: [
              {
                tool_name: 'get_order',
                args: { order_id: 'KC-4821' },
                verdict: 'allow',
                reason: "'get_order' is permitted and all checks passed",
                result_summary: 'HTTP 200: delivered',
                executed: true,
              },
              {
                tool_name: 'create_refund',
                args: { order_id: 'KC-4821', amount_inr: 1499, reason: 'damaged on arrival' },
                verdict: 'allow',
                reason: "'create_refund' is permitted and all checks passed",
                result_summary: 'HTTP 201: refund RF-1123 initiated',
                executed: true,
              },
            ],
            steps: stepsFor({
              retrieve: { n_results: 1 },
              validate: { verdict: 'allow', rule: 'actions.create_refund.max_amount_inr', tool: 'create_refund' },
              tool: { tool: 'create_refund' },
            }),
            created_at: new Date(Date.now() - 2.1 * 3_600_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'user',
            content: 'Great, thanks for the refund!',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
          },
        ],
      },
      {
        id: mockId('conv'),
        customer_label: 'Arjun M.',
        customer_ref: '+91-98765-00002',
        status: 'handoff',
        channel: 'widget',
        last_message_preview: 'This is the third time, I want a manager.',
        last_message_at: new Date(Date.now() - 12 * 60_000).toISOString(),
        created_at: new Date(Date.now() - 20 * 60_000).toISOString(),
        updated_at: new Date(Date.now() - 12 * 60_000).toISOString(),
        handoff: {
          id: mockId('handoff'),
          reason: 'Rs5,000 refund exceeds the Rs2,000 auto-approval limit (actions.create_refund.max_amount_inr).',
          confidence: 0.38,
          claimed_by: null,
          created_at: new Date(Date.now() - 12 * 60_000).toISOString(),
        },
        messages: [
          {
            id: mockId('msg'),
            role: 'user',
            content: 'I want a full refund for my Rs5,000 order, it never shipped.',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 20 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'assistant',
            content: "I'm connecting you with a member of our team who can help with this.",
            citations: [],
            actions: [
              {
                tool_name: 'create_refund',
                args: { order_id: 'KC-5190', amount_inr: 5000, reason: 'never shipped' },
                verdict: 'escalate',
                reason: 'amount_inr=5000 exceeds the configured limit of 2000 (rule: actions.create_refund.max_amount_inr)',
                result_summary: null,
                executed: false,
              },
            ],
            steps: stepsFor({
              retrieve: { n_results: 0 },
              validate: { verdict: 'escalate', rule: 'actions.create_refund.max_amount_inr', tool: 'create_refund' },
            }),
            created_at: new Date(Date.now() - 19 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'user',
            content: 'This is the third time, I want a manager.',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 12 * 60_000).toISOString(),
          },
        ],
      },
    ]
  }

  if (slug === 'carefirst-clinic') {
    return [
      {
        id: mockId('conv'),
        customer_label: 'Wei L.',
        customer_ref: '+91-9000000001',
        status: 'handoff',
        channel: 'widget',
        last_message_preview: 'Is this medication safe to take with my blood pressure pills?',
        last_message_at: new Date(Date.now() - 45 * 60_000).toISOString(),
        created_at: new Date(Date.now() - 50 * 60_000).toISOString(),
        updated_at: new Date(Date.now() - 45 * 60_000).toISOString(),
        handoff: {
          id: mockId('handoff'),
          reason: 'Escalation topic matched: medication_question.',
          confidence: 0.12,
          claimed_by: 'agent_rina',
          created_at: new Date(Date.now() - 45 * 60_000).toISOString(),
        },
        messages: [
          {
            id: mockId('msg'),
            role: 'user',
            content: 'Is this medication safe to take with my blood pressure pills?',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 50 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'assistant',
            content: "I'm not able to give medical advice -- connecting you with a member of our care team now.",
            citations: [],
            actions: [],
            steps: stepsFor({ retrieve: { n_results: 0 } }),
            created_at: new Date(Date.now() - 49 * 60_000).toISOString(),
          },
        ],
      },
      {
        id: mockId('conv'),
        customer_label: 'Fatima A.',
        customer_ref: '+91-9000000002',
        status: 'bot',
        channel: 'widget',
        last_message_preview: 'Can I reschedule to next Tuesday afternoon?',
        last_message_at: new Date(Date.now() - 5 * 60_000).toISOString(),
        created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
        updated_at: new Date(Date.now() - 5 * 60_000).toISOString(),
        handoff: null,
        messages: [
          {
            id: mockId('msg'),
            role: 'user',
            content: 'Can I reschedule to next Tuesday afternoon?',
            citations: [],
            actions: [],
            steps: [],
            created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
          },
        ],
      },
    ]
  }

  return [
    {
      id: mockId('conv'),
      customer_label: 'Devon K.',
      customer_ref: '+91-98765-00009',
      status: 'handoff',
      channel: 'widget',
      last_message_preview: "I think I'm being charged fraudulently, this is illegal.",
      last_message_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      created_at: new Date(Date.now() - 4 * 60_000).toISOString(),
      updated_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      handoff: {
        id: mockId('handoff'),
        reason: 'Escalation topic matched: fraud_report.',
        confidence: 0.05,
        claimed_by: null,
        created_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      },
      messages: [
        {
          id: mockId('msg'),
          role: 'user',
          content: "I think I'm being charged fraudulently, this is illegal.",
          citations: [],
          actions: [],
          steps: [],
          created_at: new Date(Date.now() - 4 * 60_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'assistant',
          content: 'I understand this is serious -- connecting you to a specialist right away.',
          citations: [],
          actions: [],
          steps: stepsFor({ retrieve: { n_results: 0 } }),
          created_at: new Date(Date.now() - 3.5 * 60_000).toISOString(),
        },
      ],
    },
    {
      id: mockId('conv'),
      customer_label: 'Alex P.',
      customer_ref: '+91-98765-00001',
      status: 'closed',
      channel: 'widget',
      last_message_preview: 'Got it, thank you!',
      last_message_at: new Date(Date.now() - 26 * 3_600_000).toISOString(),
      created_at: new Date(Date.now() - 26.2 * 3_600_000).toISOString(),
      updated_at: new Date(Date.now() - 26 * 3_600_000).toISOString(),
      handoff: null,
      messages: [
        {
          id: mockId('msg'),
          role: 'user',
          content: "What's my current balance on loan #QL-5001?",
          citations: [],
          actions: [],
          steps: [],
          created_at: new Date(Date.now() - 26.2 * 3_600_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'assistant',
          content: 'Your outstanding balance is Rs32,000, next payment due in 12 days [1].',
          citations: [docFor('Payment Schedule §1, p.1')],
          actions: [
            {
              tool_name: 'get_loan',
              args: { loan_id: 'QL-5001' },
              verdict: 'allow',
              reason: "'get_loan' is permitted and all checks passed",
              result_summary: 'HTTP 200: active, outstanding 32000',
              executed: true,
            },
          ],
          steps: stepsFor({
            retrieve: { n_results: 1 },
            validate: { verdict: 'allow', rule: 'actions.get_loan.allowed', tool: 'get_loan' },
            tool: { tool: 'get_loan' },
          }),
          created_at: new Date(Date.now() - 26.1 * 3_600_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'user',
          content: 'Got it, thank you!',
          citations: [],
          actions: [],
          steps: [],
          created_at: new Date(Date.now() - 26 * 3_600_000).toISOString(),
        },
      ],
    },
  ]
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

interface TenantMockState {
  documents: DocumentSummary[]
  configVersions: ConfigVersion[]
  tools: ToolSummary[]
  webhookEndpoints: WebhookEndpoint[]
  webhookDeliveries: Record<string, WebhookDelivery[]>
  conversations: FixtureConversation[]
  apiKeys: { id: string; name: string; key_prefix: string; scopes: string[]; created_at: string; revoked_at: string | null; last_used_at: string | null }[]
}

const stateBySlug = new Map<TenantSlug, TenantMockState>()

export function getTenantState(slug: TenantSlug): TenantMockState {
  let state = stateBySlug.get(slug)
  if (!state) {
    const webhooks = seedWebhooks(slug)
    state = {
      documents: seedDocuments(slug),
      configVersions: seedConfigVersions(slug),
      tools: seedTools(slug),
      webhookEndpoints: webhooks.endpoints,
      webhookDeliveries: webhooks.deliveries,
      conversations: seedConversations(slug),
      apiKeys: [
        {
          id: mockId('key'),
          name: 'Demo admin key',
          key_prefix: TENANTS[slug].adminKey.slice(0, 12),
          scopes: ['admin'],
          created_at: new Date(Date.now() - 14 * 86_400_000).toISOString(),
          revoked_at: null,
          last_used_at: new Date().toISOString(),
        },
        {
          id: mockId('key'),
          name: 'Website widget',
          key_prefix: TENANTS[slug].widgetKey.slice(0, 12),
          scopes: ['widget'],
          created_at: new Date(Date.now() - 14 * 86_400_000).toISOString(),
          revoked_at: null,
          last_used_at: new Date(Date.now() - 600_000).toISOString(),
        },
      ],
    }
    stateBySlug.set(slug, state)
  }
  return state
}

export function resetAllMockState(): void {
  stateBySlug.clear()
}
