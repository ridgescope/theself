'use client';

import { Suspense, useEffect } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { authApi } from '@/lib/auth-api';
import { useAuth } from '@/hooks/use-auth';

const SETUP_URL = 'https://github.com/ridgescope/theself#sign-in-with-google';

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <Login />
    </Suspense>
  );
}

function Login() {
  const { isAuthenticated } = useAuth();
  const router = useRouter();
  // The backend sends the browser back here with the reason a Google sign-in did not happen
  const error = useSearchParams().get('error');

  useEffect(() => {
    // Signed in already (a session cookie set by hand, or another tab): nothing to do here
    if (isAuthenticated) {
      router.replace('/');
    }
  }, [isAuthenticated, router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-50">
      <div className="max-w-md w-full space-y-8 p-8 bg-white rounded-lg shadow">
        <div className="text-center">
          <h1 className="text-3xl font-bold text-gray-900">theself</h1>
          <p className="mt-2 text-gray-600">Sign in to continue</p>
        </div>

        {error === 'access_denied' && (
          <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            This Google account may not sign in here. Sign-up is open to the addresses in the server&apos;s{' '}
            <code>ALLOWED_EMAIL</code> and to people invited to an organization.
          </p>
        )}

        {error === 'google_not_configured' && (
          <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            Google sign-in is not set up on this server: the backend has no <code>GOOGLE_CLIENT_ID</code>. See{' '}
            <a href={SETUP_URL} className="font-medium underline">
              how to set it up
            </a>
            , or sign in with a session token as the README describes.
          </p>
        )}

        <a
          href={authApi.getGoogleAuthUrl()}
          className="w-full flex items-center justify-center gap-3 px-4 py-3 border border-gray-300 rounded-lg shadow-sm bg-white hover:bg-gray-50 transition-colors"
        >
          <svg className="w-5 h-5" viewBox="0 0 24 24">
            <path
              fill="#4285F4"
              d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
            />
            <path
              fill="#34A853"
              d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
            />
            <path
              fill="#FBBC05"
              d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
            />
            <path
              fill="#EA4335"
              d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
            />
          </svg>
          <span className="text-gray-700 font-medium">Sign in with Google</span>
        </a>
      </div>
    </div>
  );
}
