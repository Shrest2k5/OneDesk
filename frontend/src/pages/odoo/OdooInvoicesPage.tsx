import React from 'react'
import { integrationsApi } from '@/api/integrations'
import { StandardizedInvoicesView } from '@/components/invoices/StandardizedInvoicesView'

export const OdooInvoicesPage: React.FC = () => (
  <StandardizedInvoicesView
    product="erp"
    provider="odoo"
    title="Odoo Customer Invoices"
    description="Standardized customer invoices from the connected Odoo instance."
    noConnectionTitle="No Odoo Connection Selected"
    noConnectionDescription="Connect an external Odoo ERP instance to view customer invoices."
    emptyDescription="Synchronize the connected Odoo instance to retrieve customer invoices."
    refresh={integrationsApi.refreshOdooInvoices}
  />
)
