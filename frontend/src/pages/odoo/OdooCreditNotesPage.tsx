import React from 'react'
import { Receipt } from 'lucide-react'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import { StandardizedCreditNotesView } from '@/components/creditNotes/StandardizedCreditNotesView'

export const OdooCreditNotesPage: React.FC = () => {
  const { getIntegrationForProduct, isLoading } = useIntegrations()
  const integration = getIntegrationForProduct('erp')
  const integrationId = integration?.provider === 'odoo' ? integration.id : null

  if (isLoading || !integrationId) {
    return <Card><EmptyState icon={Receipt} title="No Odoo connection selected" description="Connect an external Odoo ERP instance to view credit notes and refunds." actionLabel="Go to Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>
  }

  return <StandardizedCreditNotesView product="erp" provider="odoo" title="Odoo Credit Notes & Refunds" description="Customer credit notes and vendor refunds from Odoo." emptyDescription="Synchronize the connected Odoo instance to retrieve credit notes." refresh={() => integrationsApi.refreshOdooCreditNotes(integrationId)} />
}
