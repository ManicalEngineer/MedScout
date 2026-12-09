import type { MetadataRoute } from 'next'
import { SITE_URL } from '@/lib/stores'

const PATHS = [
  '', '/pricing', '/faq', '/guides/adhd-medication-shortage',
  '/guides/medscout-vs-calling-pharmacies', '/privacy', '/terms',
]

export default function sitemap(): MetadataRoute.Sitemap {
  return PATHS.map((p) => ({ url: `${SITE_URL}${p}` }))
}
