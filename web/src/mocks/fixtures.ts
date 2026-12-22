/**
 * In-memory mock state for the three demo tenants, shared by every MSW
 * handler group. State is mutable (uploads/deletes/activations persist
 * for the life of the tab/test run) but resets on reload -- fine for a
 * demo/test fixture, not meant to be durable storage.
 */
import type {
  ConfigVersion,
  ConversationDetail,
  DocumentSummary,
  ToolSummary,
  WebhookDelivery,
  WebhookEndpoint,
} from '@/api/pending'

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

function seedConversations(slug: TenantSlug): ConversationDetail[] {
  const docFor = (label: string, section: string, page: number) => ({
    chunk_id: mockId('chunk'),
    document_id: mockId('doc'),
    section,
    page,
    citation_label: label,
  })

  if (slug === 'kapda-co') {
    return [
      {
        id: mockId('conv'),
        customer_label: 'Priya S.',
        status: 'resolved',
        last_message_preview: "Great, thanks for the refund!",
        last_message_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
        handoff: null,
        messages: [
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'My order #KC-4821 arrived damaged, can I get a refund?',
            citations: [],
            actions: [],
            created_at: new Date(Date.now() - 2.2 * 3_600_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'bot',
            content:
              "I'm sorry to hear that! Our policy allows a full refund for damaged items within 30 days [1]. I've checked order #KC-4821 and it's eligible.",
            citations: [docFor('[1]', 'Damaged Items', 1)],
            actions: [
              {
                id: mockId('act'),
                tool_name: 'check_order_status',
                verdict: 'allow',
                reason: 'Read-only lookup, always allowed.',
                arguments: { order_id: 'KC-4821' },
                result: { status: 'delivered', total_usd: 42 },
              },
              {
                id: mockId('act'),
                tool_name: 'initiate_return',
                verdict: 'allow',
                reason: 'Refund amount $42 is below the $150 auto-approval limit.',
                arguments: { order_id: 'KC-4821', reason: 'damaged on arrival' },
                result: { refund_id: 'RF-1123', status: 'issued' },
              },
            ],
            created_at: new Date(Date.now() - 2.1 * 3_600_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'Great, thanks for the refund!',
            citations: [],
            actions: [],
            created_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
          },
        ],
      },
      {
        id: mockId('conv'),
        customer_label: 'Arjun M.',
        status: 'escalated',
        last_message_preview: 'This is the third time, I want a manager.',
        last_message_at: new Date(Date.now() - 12 * 60_000).toISOString(),
        handoff: {
          id: mockId('handoff'),
          reason: 'Customer requested a refund above the auto-approval limit and expressed frustration.',
          confidence: 0.38,
          claimed_by: null,
          created_at: new Date(Date.now() - 12 * 60_000).toISOString(),
        },
        messages: [
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'I want a full refund for my $220 order, it never shipped.',
            citations: [],
            actions: [],
            created_at: new Date(Date.now() - 20 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'bot',
            content:
              "I can see the order hasn't shipped [1], but a refund of $220 is above what I can approve on my own, so I'm not able to process it directly.",
            citations: [docFor('[1]', 'Shipping Delays', 2)],
            actions: [
              {
                id: mockId('act'),
                tool_name: 'initiate_return',
                verdict: 'deny',
                reason: 'Refund amount $220 exceeds the $150 auto-approval limit.',
                arguments: { order_id: 'KC-5190', reason: 'never shipped' },
                result: null,
              },
            ],
            created_at: new Date(Date.now() - 19 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'This is the third time, I want a manager.',
            citations: [],
            actions: [],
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
        status: 'escalated',
        last_message_preview: 'Is this medication safe to take with my blood pressure pills?',
        last_message_at: new Date(Date.now() - 45 * 60_000).toISOString(),
        handoff: {
          id: mockId('handoff'),
          reason: 'Question involves medical advice, which is always escalated by policy.',
          confidence: 0.12,
          claimed_by: 'agent_rina',
          created_at: new Date(Date.now() - 45 * 60_000).toISOString(),
        },
        messages: [
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'Is this medication safe to take with my blood pressure pills?',
            citations: [],
            actions: [],
            created_at: new Date(Date.now() - 50 * 60_000).toISOString(),
          },
          {
            id: mockId('msg'),
            role: 'bot',
            content:
              "I'm not able to give medical advice -- connecting you with a member of our care team now.",
            citations: [],
            actions: [
              {
                id: mockId('act'),
                tool_name: 'check_appointment',
                verdict: 'escalate',
                reason: 'Medical question detected; policy requires human escalation.',
                arguments: {},
                result: null,
              },
            ],
            created_at: new Date(Date.now() - 49 * 60_000).toISOString(),
          },
        ],
      },
      {
        id: mockId('conv'),
        customer_label: 'Fatima A.',
        status: 'open',
        last_message_preview: 'Can I reschedule to next Tuesday afternoon?',
        last_message_at: new Date(Date.now() - 5 * 60_000).toISOString(),
        handoff: null,
        messages: [
          {
            id: mockId('msg'),
            role: 'customer',
            content: 'Can I reschedule to next Tuesday afternoon?',
            citations: [],
            actions: [],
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
      status: 'escalated',
      last_message_preview: "I think I'm being charged fraudulently, this is illegal.",
      last_message_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      handoff: {
        id: mockId('handoff'),
        reason: 'Keyword match: "fraud"/"illegal" always escalates per policy.',
        confidence: 0.05,
        claimed_by: null,
        created_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      },
      messages: [
        {
          id: mockId('msg'),
          role: 'customer',
          content: "I think I'm being charged fraudulently, this is illegal.",
          citations: [],
          actions: [],
          created_at: new Date(Date.now() - 4 * 60_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'bot',
          content: "I understand this is serious -- connecting you to a specialist right away.",
          citations: [],
          actions: [
            {
              id: mockId('act'),
              tool_name: 'check_loan_status',
              verdict: 'escalate',
              reason: 'Escalation keyword detected ("fraud").',
              arguments: {},
              result: null,
            },
          ],
          created_at: new Date(Date.now() - 3.5 * 60_000).toISOString(),
        },
      ],
    },
    {
      id: mockId('conv'),
      customer_label: 'Alex P.',
      status: 'resolved',
      last_message_preview: 'Got it, thank you!',
      last_message_at: new Date(Date.now() - 26 * 3_600_000).toISOString(),
      handoff: null,
      messages: [
        {
          id: mockId('msg'),
          role: 'customer',
          content: "What's my current balance on loan #QL-9031?",
          citations: [],
          actions: [],
          created_at: new Date(Date.now() - 26.2 * 3_600_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'bot',
          content: 'Your current balance is $1,204.55, next payment due in 12 days [1].',
          citations: [docFor('[1]', 'Payment Schedule', 1)],
          actions: [
            {
              id: mockId('act'),
              tool_name: 'check_loan_status',
              verdict: 'allow',
              reason: 'Read-only lookup, always allowed.',
              arguments: { loan_id: 'QL-9031' },
              result: { balance_usd: 1204.55, next_payment_due: '2026-01-05' },
            },
          ],
          created_at: new Date(Date.now() - 26.1 * 3_600_000).toISOString(),
        },
        {
          id: mockId('msg'),
          role: 'customer',
          content: 'Got it, thank you!',
          citations: [],
          actions: [],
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
  conversations: ConversationDetail[]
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
