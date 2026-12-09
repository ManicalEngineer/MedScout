import type { Metadata } from 'next'
import Link from 'next/link'
import { ContentPage } from '@/components/ContentPage'

export const metadata: Metadata = {
  title: 'MedScout vs. calling every pharmacy',
  description: 'What changes when you track the pharmacy hunt in MedScout instead of calling around from memory.',
  alternates: { canonical: '/guides/medscout-vs-calling-pharmacies' },
}

export default function VsCalling() {
  return (
    <ContentPage src="guide_vs_calling">
      <h1>MedScout vs. calling every pharmacy</h1>
      <h2>Calling around on your own</h2>
      <ul>
        <li>You remember, or forget, who you already tried</li>
        <li>&ldquo;Check back later&rdquo; lives on a sticky note</li>
        <li>You find out you&rsquo;re low when you count the pills</li>
      </ul>
      <h2>With MedScout</h2>
      <ul>
        <li>Check what others reported in the last 48 hours before you dial</li>
        <li>Each call is logged with its result and when to try again</li>
        <li>A countdown tells you when to start</li>
      </ul>
      <p>
        MedScout can&rsquo;t promise stock. If nobody near you has reported yet, you will still need to call, and
        your report helps the next person. <Link href="/guides/adhd-medication-shortage">Read the shortage guide.</Link>
      </p>
    </ContentPage>
  )
}
