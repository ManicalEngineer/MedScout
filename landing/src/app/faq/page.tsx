import type { Metadata } from 'next'
import { ContentPage } from '@/components/ContentPage'
import { FaqSection } from '@/components/FaqSection'

export const metadata: Metadata = {
  title: 'MedScout FAQ — stock reports, privacy and cost',
  description: 'How current MedScout stock reports are, what happens to your voice notes, and what you get free.',
  alternates: { canonical: '/faq' },
}

export default function Faq() {
  return (
    <ContentPage src="faq">
      <FaqSection heading="h1" />
    </ContentPage>
  )
}
