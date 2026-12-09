import type { Metadata } from 'next'
import { ContentPage } from '@/components/ContentPage'

export const metadata: Metadata = {
  title: 'MedScout pricing — free',
  description: 'MedScout is free. Share what you find to unlock other people’s stock reports.',
  alternates: { canonical: '/pricing' },
}

export default function Pricing() {
  return (
    <ContentPage src="pricing">
      <h1>MedScout is free.</h1>
      <p>There is no paid plan and there are no ads. Report what you find, get access free.</p>
      <h2>Without reporting</h2>
      <ul>
        <li>Log your pharmacy calls</li>
        <li>Track your refill countdown</li>
      </ul>
      <h2>When you share a report</h2>
      <ul>
        <li>See other people&rsquo;s stock reports on the map</li>
        <li>See the regional heatmap</li>
      </ul>
      <p>Each report you share keeps that access open for 30 days.</p>
    </ContentPage>
  )
}
