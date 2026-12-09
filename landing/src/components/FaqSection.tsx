import Link from 'next/link'
import { FAQ } from '@/content/faq'
import { JsonLd } from './JsonLd'

export function FaqSection({ heading: Heading = 'h2' }: { heading?: 'h1' | 'h2' }) {
  return (
    <section id="faq" className="mx-auto w-full max-w-2xl scroll-mt-24 px-6 py-16">
      <JsonLd
        data={{
          '@context': 'https://schema.org',
          '@type': 'FAQPage',
          mainEntity: FAQ.map((f) => ({
            '@type': 'Question',
            name: f.q,
            acceptedAnswer: { '@type': 'Answer', text: f.a },
          })),
        }}
      />
      <Heading className="mb-6 text-center text-2xl font-bold text-[#F0F6FC] sm:text-3xl">
        Questions before you trust it
      </Heading>
      {FAQ.map((f) => (
        <details key={f.q} className="border-b border-[#30363D] py-4">
          <summary className="cursor-pointer font-medium text-[#F0F6FC]">{f.q}</summary>
          <p className="mt-2 text-sm leading-relaxed text-[#8B949E]">{f.a}</p>
        </details>
      ))}
      <p className="mt-4 text-center text-sm text-[#8B949E]">
        <Link href="/privacy" className="underline hover:text-[#F97316]">Privacy policy</Link>
      </p>
    </section>
  )
}
