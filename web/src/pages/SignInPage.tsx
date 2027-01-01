import { zodResolver } from '@hookform/resolvers/zod'
import * as React from 'react'
import { useForm } from 'react-hook-form'
import { Navigate } from 'react-router-dom'
import { z } from 'zod'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useAuth } from '@/hooks/useAuth'

const schema = z.object({
  apiKey: z
    .string()
    .trim()
    .min(1, 'Enter your admin API key')
    .refine((v) => v.startsWith('sd_live_') || v.startsWith('sd_pub_'), {
      message: 'Admin keys look like sd_live_... (a widget key cannot sign in to the dashboard)',
    }),
})

type FormValues = z.infer<typeof schema>

export function SignInPage() {
  const { apiKey, signIn } = useAuth()
  const [verifyError, setVerifyError] = React.useState<string | null>(null)
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) })

  if (apiKey) return <Navigate to="/overview" replace />

  async function onSubmit(values: FormValues) {
    setVerifyError(null)
    if (values.apiKey.startsWith('sd_pub_')) {
      setVerifyError('That looks like a widget key. Sign in with an admin key (sd_live_...).')
      return
    }
    signIn(values.apiKey)
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <Card className="w-full max-w-sm">
        <form onSubmit={handleSubmit(onSubmit)} noValidate>
          <CardHeader>
            <CardTitle>Sign in to SupportDesk</CardTitle>
            <CardDescription>Paste your tenant admin API key to continue.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="apiKey">Admin API key</Label>
              <Input
                id="apiKey"
                type="password"
                autoComplete="off"
                placeholder="sd_live_..."
                aria-invalid={Boolean(errors.apiKey)}
                aria-describedby={errors.apiKey ? 'apiKey-error' : undefined}
                {...register('apiKey')}
              />
              {errors.apiKey && (
                <p id="apiKey-error" role="alert" className="text-destructive text-sm">
                  {errors.apiKey.message}
                </p>
              )}
              {verifyError && (
                <p role="alert" className="text-destructive text-sm">
                  {verifyError}
                </p>
              )}
            </div>
            <p className="text-muted-foreground text-xs">
              Demo keys: <code className="font-mono">sd_live_demo_kapda_co_0000000000</code>,{' '}
              <code className="font-mono">sd_live_demo_carefirst_0000000000</code>,{' '}
              <code className="font-mono">sd_live_demo_quicklend_0000000000</code>. Kept only in this
              tab's session storage; closing the tab signs you out.
            </p>
          </CardContent>
          <CardFooter>
            <Button type="submit" className="w-full" disabled={isSubmitting}>
              {isSubmitting ? 'Signing in...' : 'Sign in'}
            </Button>
          </CardFooter>
        </form>
      </Card>
    </div>
  )
}
