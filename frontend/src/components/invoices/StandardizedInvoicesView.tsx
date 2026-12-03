import React, { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BadgeDollarSign, ChevronDown, ChevronRight, Layers, RefreshCw, Search } from 'lucide-react'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import { Card } from '@/components/common/Card'
import { Button } from '@/components/common/Button'
import { Badge, type BadgeVariant } from '@/components/common/Badge'
import { EmptyState } from '@/components/common/EmptyState'
import { Pagination } from '@/components/common/Pagination'
import { TableSkeleton } from '@/components/common/LoadingSkeleton'
import { formatDate } from '@/lib/utils'
import type { DocumentStatus, PaymentStatus } from '@/types/standardizedInvoice'

interface Props {
  product: 'books' | 'erp'
  provider: 'zoho' | 'odoo'
  title: string
  description: string
  noConnectionTitle: string
  noConnectionDescription: string
  emptyDescription: string
  refresh: (integrationId: string) => Promise<unknown>
}

const money = (value: string | number | null | undefined, currency?: string | null) => {
  if (value === null || value === undefined || value === '') return '—'
  const amount = Number(value)
  return Number.isFinite(amount) ? `${currency || ''} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim() : '—'
}

const statusVariant = (value: string): BadgeVariant => {
  if (value === 'paid' || value === 'posted') return 'active'
  if (value === 'cancelled') return 'failed'
  if (value === 'issued' || value === 'in_payment') return 'primary'
  if (value === 'unpaid' || value === 'partially_paid' || value === 'draft') return 'pending'
  return 'neutral'
}

const StatusBadge: React.FC<{ value: DocumentStatus | PaymentStatus }> = ({ value }) => (
  <Badge variant={statusVariant(value)}>{value.replaceAll('_', ' ')}</Badge>
)

export const StandardizedInvoicesView: React.FC<Props> = (props) => {
  const { getIntegrationForProduct, isLoading: integrationsLoading } = useIntegrations()
  const selected = getIntegrationForProduct(props.product)
  const integrationId = selected?.provider === props.provider ? selected.id : null
  const ready = Boolean(!integrationsLoading && integrationId)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [documentStatus, setDocumentStatus] = useState<DocumentStatus | ''>('')
  const [paymentStatus, setPaymentStatus] = useState<PaymentStatus | ''>('')
  const [customerId, setCustomerId] = useState('')
  const [sortBy, setSortBy] = useState<'invoice_date' | 'total'>('invoice_date')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')
  const [expanded, setExpanded] = useState<string | null>(null)
  const queryClient = useQueryClient()

  const invoices = useQuery({
    queryKey: ['standardized-invoices', props.product, props.provider, integrationId, page, search, documentStatus, paymentStatus, customerId, sortBy, sortOrder],
    queryFn: () => integrationsApi.listStandardizedInvoices(integrationId!, {
      page, per_page: 25, search: search || undefined, document_status: documentStatus || undefined,
      payment_status: paymentStatus || undefined, customer_id: customerId || undefined, sort_by: sortBy, sort_order: sortOrder,
    }),
    enabled: ready,
  })
  const refresh = useMutation({
    mutationFn: () => props.refresh(integrationId!),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['standardized-invoices', props.product, props.provider, integrationId] }),
  })
  useEffect(() => setPage(1), [integrationId, search, documentStatus, paymentStatus, customerId, sortBy, sortOrder])

  if (!integrationId) return <Card><EmptyState icon={BadgeDollarSign} title={props.noConnectionTitle} description={props.noConnectionDescription} actionLabel="Go to Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>

  const response = invoices.data
  return <div className="space-y-6">
    {refresh.isError && <div className="rounded-lg bg-red-50 p-3 text-xs text-red-700">Synchronization failed: {(refresh.error as Error).message}</div>}
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"><div><h2 className="text-xl font-bold text-slate-900">{props.title}</h2><p className="text-sm text-slate-500">{props.description}</p><p className="text-xs text-indigo-600 mt-1">{selected?.connection_name} · {props.provider === 'zoho' ? 'Zoho Books' : 'Odoo'}</p></div><Button variant="primary" size="sm" onClick={() => refresh.mutate()} isLoading={refresh.isPending} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>Synchronize</Button></div>
    <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">{[['Total invoices', response?.pagination.total], ['Current page', response?.pagination.count], ['Provider', props.provider === 'zoho' ? 'Zoho Books' : 'Odoo']].map(([key, value]) => <Card key={String(key)} noPadding className="p-4"><div className="text-xs uppercase tracking-wider text-slate-500">{key}</div><div className="mt-2 text-xl font-bold text-slate-900">{value ?? '—'}</div></Card>)}</div>
    <Card noPadding>
      <div className="p-4 border-b border-slate-100 flex flex-col sm:flex-row gap-3"><div className="relative flex-1"><Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" /><input className="w-full bg-slate-50 border border-slate-200 rounded-lg pl-9 pr-3 py-1.5 text-xs" placeholder="Search invoice number or customer" value={search} onChange={e => setSearch(e.target.value)} /></div><input className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" placeholder="Customer ID" value={customerId} onChange={e => setCustomerId(e.target.value)} /><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={documentStatus} onChange={e => setDocumentStatus(e.target.value as DocumentStatus | '')}><option value="">All document statuses</option><option value="draft">Draft</option><option value="issued">Issued</option><option value="posted">Posted</option><option value="cancelled">Cancelled</option><option value="unknown">Unknown</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={paymentStatus} onChange={e => setPaymentStatus(e.target.value as PaymentStatus | '')}><option value="">All payment statuses</option><option value="unpaid">Unpaid</option><option value="partially_paid">Partially paid</option><option value="paid">Paid</option><option value="in_payment">In payment</option><option value="unknown">Unknown</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortBy} onChange={e => setSortBy(e.target.value as 'invoice_date' | 'total')}><option value="invoice_date">Invoice date</option><option value="total">Total amount</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortOrder} onChange={e => setSortOrder(e.target.value as 'asc' | 'desc')}><option value="desc">Newest / highest</option><option value="asc">Oldest / lowest</option></select></div>
      {invoices.isLoading ? <TableSkeleton rows={8} columns={10} /> : invoices.error ? <div className="p-8"><EmptyState icon={BadgeDollarSign} title="Unable to load standardized invoices" description={(invoices.error as Error).message} actionLabel="Retry" onAction={() => invoices.refetch()} /></div> : !response?.data.length ? <div className="p-8"><EmptyState icon={BadgeDollarSign} title="No invoices found" description={props.emptyDescription} actionLabel="Synchronize" onAction={() => refresh.mutate()} /></div> : <div className="overflow-x-auto"><table className="w-full min-w-[1050px] text-left text-xs"><thead className="bg-slate-50 text-[11px] uppercase text-slate-500"><tr><th className="p-4 w-10"></th><th className="p-4">Invoice</th><th className="p-4">Customer</th><th className="p-4">Invoice date</th><th className="p-4">Due date</th><th className="p-4 text-right">Subtotal</th><th className="p-4 text-right">Total</th><th className="p-4 text-right">Balance</th><th className="p-4">Status</th><th className="p-4">Payment</th></tr></thead><tbody className="divide-y divide-slate-100">{response.data.map(invoice => { const key = `${props.provider}-${integrationId}-${invoice.external_id}`; const isExpanded = expanded === key; return <React.Fragment key={key}><tr className="hover:bg-slate-50/60 cursor-pointer" onClick={() => setExpanded(isExpanded ? null : key)}><td className="p-4 text-slate-400">{invoice.line_items.length ? (isExpanded ? <ChevronDown className="w-4 h-4 text-indigo-600" /> : <ChevronRight className="w-4 h-4" />) : null}</td><td className="p-4 font-semibold text-slate-900">{invoice.invoice_number || '—'}<div className="text-[10px] text-slate-400 font-mono">{invoice.external_id}</div></td><td className="p-4">{invoice.customer_name || '—'}{invoice.customer_id && <div className="text-[10px] text-slate-400">Customer #{invoice.customer_id}</div>}</td><td className="p-4 text-slate-600">{formatDate(invoice.invoice_date)}</td><td className="p-4 text-slate-600">{formatDate(invoice.due_date)}</td><td className="p-4 text-right">{money(invoice.subtotal, invoice.currency_code)}</td><td className="p-4 text-right font-semibold">{money(invoice.total_amount, invoice.currency_code)}</td><td className="p-4 text-right font-semibold text-amber-700">{money(invoice.balance_due, invoice.currency_code)}</td><td className="p-4"><StatusBadge value={invoice.document_status} /></td><td className="p-4"><StatusBadge value={invoice.payment_status} /></td></tr>{isExpanded && invoice.line_items.length > 0 && <tr className="bg-slate-50/80"><td colSpan={10} className="p-4 pl-12"><div className="rounded-lg bg-white border border-slate-200 overflow-hidden shadow-sm"><div className="bg-slate-100/70 px-4 py-2 text-[11px] font-semibold text-slate-600 flex items-center gap-1.5"><Layers className="w-3.5 h-3.5 text-indigo-600" />Line Items ({invoice.line_items.length})</div><table className="w-full text-xs text-left"><thead className="border-b border-slate-100 text-[10px] uppercase text-slate-400"><tr><th className="px-4 py-2">Description</th><th className="px-4 py-2 text-right">Quantity</th><th className="px-4 py-2 text-right">Unit price</th><th className="px-4 py-2 text-right">Subtotal</th><th className="px-4 py-2 text-right">Total</th></tr></thead><tbody className="divide-y divide-slate-100">{invoice.line_items.map((line, index) => <tr key={line.external_id || index}><td className="px-4 py-2.5">{line.description || 'Item'}</td><td className="px-4 py-2.5 text-right">{line.quantity}</td><td className="px-4 py-2.5 text-right">{money(line.unit_price, invoice.currency_code)}</td><td className="px-4 py-2.5 text-right">{money(line.subtotal, invoice.currency_code)}</td><td className="px-4 py-2.5 text-right font-semibold">{money(line.total_amount, invoice.currency_code)}</td></tr>)}</tbody></table></div></td></tr>}</React.Fragment> })}</tbody></table></div>}
      <Pagination pagination={response?.pagination} onPageChange={setPage} isLoading={invoices.isFetching} />
    </Card>
  </div>
}
