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
import type { StandardBillDocumentStatus, StandardBillPaymentStatus } from '@/types/standardizedBill'

interface Props {
  product: 'books' | 'erp'
  provider: 'zoho' | 'odoo'
  title: string
  description: string
  emptyDescription: string
  refresh: (integrationId: string) => Promise<unknown>
}

const money = (value: string | number | null | undefined, currency?: string | null) => {
  if (value === null || value === undefined || value === '') return '—'
  const amount = Number(value)
  return Number.isFinite(amount) ? `${currency || ''} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim() : '—'
}

const badgeVariant = (value: string): BadgeVariant => value === 'paid' || value === 'posted' ? 'active' : value === 'cancelled' ? 'failed' : value === 'issued' || value === 'in_payment' ? 'primary' : value === 'draft' || value === 'unpaid' || value === 'partially_paid' ? 'pending' : 'neutral'
const StatusBadge: React.FC<{ value: string }> = ({ value }) => <Badge variant={badgeVariant(value)}>{value.replaceAll('_', ' ')}</Badge>

export const StandardizedBillsView: React.FC<Props> = ({ product, provider, title, description, emptyDescription, refresh }) => {
  const { getIntegrationForProduct, isLoading: integrationsLoading } = useIntegrations()
  const selected = getIntegrationForProduct(product)
  const integrationId = selected?.provider === provider ? selected.id : null
  const ready = Boolean(!integrationsLoading && integrationId)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [documentStatus, setDocumentStatus] = useState<StandardBillDocumentStatus | ''>('')
  const [paymentStatus, setPaymentStatus] = useState<StandardBillPaymentStatus | ''>('')
  const [vendorId, setVendorId] = useState('')
  const [sortBy, setSortBy] = useState<'bill_date' | 'total'>('bill_date')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')
  const [expanded, setExpanded] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const bills = useQuery({
    queryKey: ['standardized-bills', product, provider, integrationId, page, search, documentStatus, paymentStatus, vendorId, sortBy, sortOrder],
    queryFn: () => integrationsApi.listStandardizedBills(integrationId!, { page, per_page: 25, search: search || undefined, document_status: documentStatus || undefined, payment_status: paymentStatus || undefined, vendor_id: vendorId || undefined, sort_by: sortBy, sort_order: sortOrder }),
    enabled: ready,
  })
  const refreshMutation = useMutation({ mutationFn: () => refresh(integrationId!), onSuccess: () => queryClient.invalidateQueries({ queryKey: ['standardized-bills', product, provider, integrationId] }) })
  useEffect(() => setPage(1), [integrationId, search, documentStatus, paymentStatus, vendorId, sortBy, sortOrder])

  if (!integrationId) return <Card><EmptyState icon={BadgeDollarSign} title={`No ${provider === 'zoho' ? 'Zoho Books' : 'Odoo'} connection selected`} description={`Connect an external ${provider === 'zoho' ? 'Zoho Books' : 'Odoo'} integration to view vendor bills.`} actionLabel="Go to Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>
  const response = bills.data
  return <div className="space-y-6">
    {refreshMutation.isError && <div className="rounded-lg bg-red-50 p-3 text-xs text-red-700">Synchronization failed: {(refreshMutation.error as Error).message}</div>}
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"><div><h2 className="text-xl font-bold text-slate-900">{title}</h2><p className="text-sm text-slate-500">{description}</p><p className="text-xs text-indigo-600 mt-1">{selected?.connection_name} · {provider === 'zoho' ? 'Zoho Books' : 'Odoo'}</p></div><Button variant="primary" size="sm" onClick={() => refreshMutation.mutate()} isLoading={refreshMutation.isPending} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>Synchronize</Button></div>
    <Card noPadding><div className="p-4 border-b border-slate-100 flex flex-wrap gap-3"><div className="relative flex-1 min-w-[220px]"><Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" /><input className="w-full bg-slate-50 border border-slate-200 rounded-lg pl-9 pr-3 py-1.5 text-xs" placeholder="Search bill number, reference or vendor" value={search} onChange={e => setSearch(e.target.value)} /></div><input className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" placeholder="Vendor ID" value={vendorId} onChange={e => setVendorId(e.target.value)} /><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={documentStatus} onChange={e => setDocumentStatus(e.target.value as StandardBillDocumentStatus | '')}><option value="">All document statuses</option><option value="draft">Draft</option><option value="issued">Issued</option><option value="posted">Posted</option><option value="cancelled">Cancelled</option><option value="unknown">Unknown</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={paymentStatus} onChange={e => setPaymentStatus(e.target.value as StandardBillPaymentStatus | '')}><option value="">All payment statuses</option><option value="unpaid">Unpaid</option><option value="partially_paid">Partially paid</option><option value="paid">Paid</option><option value="in_payment">In payment</option><option value="unknown">Unknown</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortBy} onChange={e => setSortBy(e.target.value as 'bill_date' | 'total')}><option value="bill_date">Bill date</option><option value="total">Total amount</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortOrder} onChange={e => setSortOrder(e.target.value as 'asc' | 'desc')}><option value="desc">Newest / highest</option><option value="asc">Oldest / lowest</option></select></div>
      {bills.isLoading ? <TableSkeleton rows={8} columns={11} /> : bills.error ? <div className="p-8"><EmptyState icon={BadgeDollarSign} title="Unable to load standardized bills" description={(bills.error as Error).message} actionLabel="Retry" onAction={() => bills.refetch()} /></div> : !response?.data.length ? <div className="p-8"><EmptyState icon={BadgeDollarSign} title="No bills found" description={emptyDescription} actionLabel="Synchronize" onAction={() => refreshMutation.mutate()} /></div> : <div className="overflow-x-auto"><table className="w-full min-w-[1250px] text-left text-xs"><thead className="bg-slate-50 text-[11px] uppercase text-slate-500"><tr><th className="p-4 w-10"></th><th className="p-4">Bill</th><th className="p-4">Vendor</th><th className="p-4">Bill date</th><th className="p-4">Due date</th><th className="p-4 text-right">Subtotal</th><th className="p-4 text-right">Tax</th><th className="p-4 text-right">Total</th><th className="p-4 text-right">Paid</th><th className="p-4 text-right">Balance</th><th className="p-4">Status</th><th className="p-4">Payment</th></tr></thead><tbody className="divide-y divide-slate-100">{response.data.map(bill => { const key = `${provider}-${integrationId}-${bill.external_id}`; const isExpanded = expanded === key; return <React.Fragment key={key}><tr className="hover:bg-slate-50/60 cursor-pointer" onClick={() => setExpanded(isExpanded ? null : key)}><td className="p-4 text-slate-400">{bill.line_items.length ? (isExpanded ? <ChevronDown className="w-4 h-4 text-indigo-600" /> : <ChevronRight className="w-4 h-4" />) : null}</td><td className="p-4 font-semibold text-slate-900">{bill.bill_number || '—'}<div className="text-[10px] text-slate-400 font-mono">{bill.external_id}{bill.reference_number ? ` · ${bill.reference_number}` : ''}</div></td><td className="p-4">{bill.vendor_name || '—'}{bill.vendor_id && <div className="text-[10px] text-slate-400">Vendor #{bill.vendor_id}</div>}</td><td className="p-4 text-slate-600">{formatDate(bill.bill_date)}</td><td className="p-4 text-slate-600">{formatDate(bill.due_date)}</td><td className="p-4 text-right">{money(bill.subtotal, bill.currency_code)}</td><td className="p-4 text-right">{money(bill.tax_amount, bill.currency_code)}</td><td className="p-4 text-right font-semibold">{money(bill.total_amount, bill.currency_code)}</td><td className="p-4 text-right">{money(bill.amount_paid, bill.currency_code)}</td><td className="p-4 text-right font-semibold text-amber-700">{money(bill.balance_due, bill.currency_code)}</td><td className="p-4"><StatusBadge value={bill.document_status} /></td><td className="p-4"><StatusBadge value={bill.payment_status} /></td></tr>{isExpanded && bill.line_items.length > 0 && <tr className="bg-slate-50/80"><td colSpan={12} className="p-4 pl-12"><div className="rounded-lg bg-white border border-slate-200 overflow-hidden shadow-sm"><div className="bg-slate-100/70 px-4 py-2 text-[11px] font-semibold text-slate-600 flex items-center gap-1.5"><Layers className="w-3.5 h-3.5 text-indigo-600" />Line Items ({bill.line_items.length})</div><table className="w-full text-xs text-left"><thead className="border-b border-slate-100 text-[10px] uppercase text-slate-400"><tr><th className="px-4 py-2">Description</th><th className="px-4 py-2 text-right">Quantity</th><th className="px-4 py-2 text-right">Unit price</th><th className="px-4 py-2 text-right">Discount</th><th className="px-4 py-2 text-right">Tax</th><th className="px-4 py-2 text-right">Subtotal</th><th className="px-4 py-2 text-right">Total</th></tr></thead><tbody className="divide-y divide-slate-100">{bill.line_items.map((line, index) => <tr key={line.external_id || index}><td className="px-4 py-2.5">{line.description || 'Item'}</td><td className="px-4 py-2.5 text-right">{line.quantity ?? '—'}</td><td className="px-4 py-2.5 text-right">{money(line.unit_price, bill.currency_code)}</td><td className="px-4 py-2.5 text-right">{money(line.discount_amount, bill.currency_code)}</td><td className="px-4 py-2.5 text-right">{money(line.tax_amount, bill.currency_code)}</td><td className="px-4 py-2.5 text-right">{money(line.subtotal, bill.currency_code)}</td><td className="px-4 py-2.5 text-right font-semibold">{money(line.total_amount, bill.currency_code)}</td></tr>)}</tbody></table></div></td></tr>}</React.Fragment>})}</tbody></table></div>}
      <Pagination pagination={response?.pagination} onPageChange={setPage} isLoading={bills.isFetching} />
    </Card>
  </div>
}
