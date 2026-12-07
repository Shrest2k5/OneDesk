import React from 'react'
import { integrationsApi } from '@/api/integrations'
import { StandardizedPartiesView } from '@/components/parties/StandardizedPartiesView'

export const BooksContactsPage: React.FC = () => (
  <StandardizedPartiesView
    product="books"
    provider="zoho"
    title="Zoho Books Contacts"
    description="Standardized customers and vendors from the selected Books organization."
    noConnectionTitle="No Zoho Books Connection Selected"
    noConnectionDescription="Select or connect a Zoho Books integration and select an organization first."
    emptyDescription="Synchronize your selected organization to retrieve customers and vendors."
    refresh={integrationsApi.refreshBooksContacts}
  />
)
