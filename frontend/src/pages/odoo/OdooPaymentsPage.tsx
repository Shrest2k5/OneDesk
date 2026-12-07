import React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Receipt } from 'lucide-react'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import { StandardizedPaymentsView } from '@/components/payments/StandardizedPaymentsView'

export const OdooPaymentsPage: React.FC = () => {
  const { getIntegrationForProduct, isLoading } = useIntegrations()
  const integration = getIntegrationForProduct('erp')
  const integrationId = integration?.provider === 'odoo' ? integration.id : null
  const queryClient = useQueryClient()
  const stats = useQuery({ queryKey: ['odoo-payment-stats', integrationId], queryFn: () => integrationsApi.odooPaymentStats(integrationId!), enabled: Boolean(!isLoading && integrationId) })
  if (isLoading || !integrationId) return <Card><EmptyState icon={Receipt} title="No Odoo connection selected" description="Connect an external Odoo ERP instance to view payments." actionLabel="Go to Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>
  return <StandardizedPaymentsView product="erp" provider="odoo" title="Odoo Payments" description="Customer receipts and vendor payments from Odoo." emptyDescription="Synchronize the connected Odoo instance to retrieve payment records." stats={stats.data} onRefreshSuccess={() => queryClient.invalidateQueries({ queryKey: ['odoo-payment-stats', integrationId] })} refresh={() => integrationsApi.refreshOdooPayments(integrationId)} />
}
