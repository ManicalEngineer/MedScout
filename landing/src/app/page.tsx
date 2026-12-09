import { HeroSection } from '@/components/HeroSection'
import { FeaturesSection } from '@/components/FeaturesSection'
import { CTASection } from '@/components/CTASection'
import { PressSection } from '@/components/PressSection'
import { SiteNav } from '@/components/SiteNav'
import { FounderSection, TestimonialSection } from '@/components/ProofSections'
import { FaqSection } from '@/components/FaqSection'
import { JsonLd } from '@/components/JsonLd'
import { getQrSvg } from '@/lib/qr'
import { APP_STORE_URL, PLAY_STORE_URL, SITE_URL } from '@/lib/stores'

const SCHEMA = {
  '@context': 'https://schema.org',
  '@graph': [
    { '@type': 'Organization', name: 'MedScout', url: SITE_URL },
    {
      '@type': 'MobileApplication',
      name: 'MedScout',
      description: 'Find ADHD medication in stock.',
      applicationCategory: 'HealthApplication',
      operatingSystem: 'iOS, Android',
      offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
      installUrl: [APP_STORE_URL, PLAY_STORE_URL],
    },
  ],
}

export default async function Home() {
  // Generated at build time; the page stays static.
  const qrSvg = await getQrSvg()
  return (
    <>
      <JsonLd data={SCHEMA} />
      <SiteNav />
      <HeroSection qrSvg={qrSvg} />
      <PressSection />
      <FounderSection />
      <FeaturesSection />
      <TestimonialSection />
      <FaqSection />
      <CTASection qrSvg={qrSvg} />
    </>
  )
}
