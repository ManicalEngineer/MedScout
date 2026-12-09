import type { Metadata } from 'next'
import Link from 'next/link'
import { ContentPage } from '@/components/ContentPage'

export const metadata: Metadata = {
  title: 'How to find a pharmacy with Adderall or Vyvanse in stock — MedScout',
  description: 'What to do during the ADHD medication shortage: when to start calling, what to ask, and how to check before you drive.',
  alternates: { canonical: '/guides/adhd-medication-shortage' },
}

export default function Shortage() {
  return (
    <ContentPage src="guide_shortage">
      <h1>How do I find a pharmacy with Adderall or Vyvanse in stock during the shortage?</h1>
      <p>
        ADHD stimulants have been hard to find at times since the FDA announced an Adderall shortage in late 2022.
        What is out of stock changes by drug, strength and pharmacy. The{' '}
        <a href="https://www.accessdata.fda.gov/scripts/drugshortages/default.cfm">FDA drug shortage list</a>{' '}
        shows the current national picture, but not what your pharmacy has today.
      </p>
      <h2>Start before you run out</h2>
      <p>Work out your run-out date and start looking about a week ahead.</p>
      <h2>Ask three things on every call</h2>
      <ul>
        <li>Do you have my medication and strength in stock?</li>
        <li>If not, when is your next shipment?</li>
        <li>What do you need from my prescriber to fill it here?</li>
      </ul>
      <h2>Write down every answer</h2>
      <p>So you don&rsquo;t call the same place twice, and you know who to try again after their delivery.</p>
      <h2>Talk to your prescriber early</h2>
      <p>
        Stimulants are controlled substances, so changing pharmacies can mean asking for a new prescription.
        Your prescriber or pharmacist can also tell you about alternatives. Don&rsquo;t change your dose on your own.
      </p>
      <p>
        MedScout keeps the call log and countdown for you.{' '}
        <Link href="/guides/medscout-vs-calling-pharmacies">See how it compares with calling around.</Link>
      </p>
    </ContentPage>
  )
}
