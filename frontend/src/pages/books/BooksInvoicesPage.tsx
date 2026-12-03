import React from 'react'
import { integrationsApi } from '@/api/integrations'
import { StandardizedInvoicesView } from '@/components/invoices/StandardizedInvoicesView'

export const BooksInvoicesPage: React.FC = () => (
  <StandardizedInvoicesView
    product="books"
    provider="zoho"
    title="Zoho Books Sales Invoices"
    description="Standardized sales invoices from the selected Books organization."
    noConnectionTitle="No Zoho Books Connection Selected"
    noConnectionDescription="Select or connect a Zoho Books integration and select an organization first."
    emptyDescription="Synchronize your selected organization to retrieve sales invoices."
    refresh={integrationsApi.refreshBooksInvoices}
  />
)
