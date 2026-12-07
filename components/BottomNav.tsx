import React from 'react';
import { View } from '../types';

interface BottomNavProps {
  currentView: View;
  onViewChange: (view: View) => void;
}

const BottomNav: React.FC<BottomNavProps> = ({ currentView, onViewChange }) => {
  const isCameraActive = currentView === View.CAMERA;
  
  const NavItem = ({ view, icon, label }: { view: View; icon: string; label: string }) => {
    const isActive = currentView === view;
    return (
      <button 
        type="button"
        onClick={() => onViewChange(view)}
        aria-current={isActive ? 'page' : undefined}
        className={`relative flex h-14 w-12 flex-col items-center justify-center gap-1 rounded-2xl transition-all duration-300 ${isActive ? 'bg-white/[0.07] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]' : 'text-white/30 hover:bg-white/[0.04] hover:text-white/65'}`}
      >
        <span className={`material-symbols-outlined text-[23px] transition-transform duration-300 ${isActive ? 'icon-filled text-primary drop-shadow-[0_0_10px_rgba(17,196,212,0.35)]' : 'scale-95'}`}>{icon}</span>
        <span className={`text-[10px] font-medium font-serif leading-none ${isActive ? 'text-white/90' : 'text-white/35'}`}>{label}</span>
        {isActive && (
          <span className="absolute -bottom-1 h-0.5 w-5 rounded-full bg-primary shadow-[0_0_10px_rgba(17,196,212,0.6)]" />
        )}
      </button>
    );
  };

  return (
    <nav className="fixed bottom-0 left-0 right-0 max-w-md mx-auto z-50" aria-label="底部导航">
      {/* Glassmorphism Background */}
      <div className="absolute inset-0 bg-[#080c0d]/95 backdrop-blur-xl border-t border-white/5"></div>
      
      <div className="relative flex h-20 items-center justify-between px-7 pb-2">
        <NavItem view={View.HOME} icon="home_app_logo" label="首页" />
        <NavItem view={View.LOG} icon="edit_note" label="日志" />
        
        {/* Spacer for the central button */}
        <div className="w-20"></div>
        
        <NavItem view={View.CHAT} icon="chat_bubble" label="AI" />
        <NavItem view={View.PROFILE} icon="person" label="我的" />
      </div>

      {/* Floating Central Prism Button */}
      <div className="absolute -top-9 left-1/2 flex -translate-x-1/2 flex-col items-center gap-1.5">
        <div className="relative flex items-center justify-center">
          {/* Outer Soft Breathing Aura */}
          <div
            className={`prism-breathe pointer-events-none absolute -inset-2 rounded-full blur-md transition-colors duration-500 ${
              isCameraActive
                ? 'bg-[radial-gradient(circle,rgba(17,196,212,0.52)_0%,rgba(157,78,221,0.18)_55%,transparent_75%)]'
                : 'bg-[radial-gradient(circle,rgba(17,196,212,0.34)_0%,rgba(122,160,160,0.1)_55%,transparent_75%)]'
            }`}
          />

          {/* Glass Halo Ring with 1.5px Orbiting Spectral Rim */}
          <div
            className={`relative overflow-hidden rounded-full p-[1.5px] transition-all duration-500 ${
              isCameraActive
                ? 'shadow-[0_0_28px_rgba(17,196,212,0.45),0_12px_28px_rgba(0,0,0,0.65)]'
                : 'shadow-[0_10px_28px_rgba(0,0,0,0.6),0_0_18px_rgba(17,196,212,0.22)]'
            }`}
          >
            {/* Rotating Spectral Conic Ring */}
            <div
              className="prism-orbit pointer-events-none absolute -inset-4 opacity-85"
              style={{
                background:
                  'conic-gradient(from 0deg, rgba(17,196,212,0.9) 0deg, rgba(165,243,252,0.95) 38deg, rgba(157,78,221,0.45) 82deg, rgba(255,255,255,0.08) 145deg, rgba(17,196,212,0.2) 220deg, rgba(217,164,65,0.25) 280deg, rgba(17,196,212,0.9) 360deg)',
              }}
            />

            <button
              type="button"
              onClick={() => onViewChange(View.CAMERA)}
              aria-label="拍照或从相册记录饮食"
              className="group relative flex h-[68px] w-[68px] items-center justify-center overflow-hidden rounded-full bg-gradient-to-b from-[#132225] via-[#0b1315] to-[#070b0c] shadow-[inset_0_1px_1px_rgba(255,255,255,0.22),inset_0_-10px_18px_rgba(0,0,0,0.65)] transition-transform duration-300 ease-out hover:scale-[1.03] active:scale-95"
            >
              {/* Subtle Spectral Refraction Glows */}
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_30%_75%,rgba(17,196,212,0.24),transparent_58%)]" />
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_76%_24%,rgba(157,78,221,0.16),transparent_52%)]" />
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_50%_0%,rgba(255,255,255,0.18),transparent_52%)]" />

              {/* Diagonal Glass Sheen */}
              <div className="prism-sheen pointer-events-none absolute -inset-y-4 w-7 bg-gradient-to-r from-transparent via-white/30 to-transparent blur-[1px]" />

              {/* Inner Precision Bezel */}
              <div className="pointer-events-none absolute inset-[3px] rounded-full border border-white/[0.08]" />

              {/* High-Craft 3D Faceted Prism SVG */}
              <svg
                className="prism-float relative z-10 h-9 w-9 translate-y-[1px] drop-shadow-[0_4px_12px_rgba(17,196,212,0.55)] transition-transform duration-500 ease-out group-hover:scale-110"
                viewBox="0 0 32 32"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
              >
                <defs>
                  <linearGradient id="prism_left_face" x1="16" y1="4.5" x2="5" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#67f3ff" />
                    <stop offset="52%" stopColor="#11c4d4" />
                    <stop offset="100%" stopColor="#0a5b66" />
                  </linearGradient>
                  <linearGradient id="prism_right_face" x1="16" y1="4.5" x2="27" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#dff6f7" stopOpacity="0.95" />
                    <stop offset="55%" stopColor="#7aa0a0" stopOpacity="0.82" />
                    <stop offset="100%" stopColor="#234146" stopOpacity="0.92" />
                  </linearGradient>
                  <linearGradient id="prism_base_face" x1="16" y1="18.2" x2="16" y2="24.5" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#123035" />
                    <stop offset="100%" stopColor="#060d0e" />
                  </linearGradient>
                  <linearGradient id="prism_edge_hi" x1="16" y1="4.5" x2="16" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#ffffff" stopOpacity="0.95" />
                    <stop offset="100%" stopColor="#67f3ff" stopOpacity="0.25" />
                  </linearGradient>
                </defs>

                {/* Left Illuminated Facet */}
                <path
                  d="M16 4.5L5.2 23.6L16 18.2V4.5Z"
                  fill="url(#prism_left_face)"
                />
                {/* Right Mineral Facet */}
                <path
                  d="M16 4.5L26.8 23.6L16 18.2V4.5Z"
                  fill="url(#prism_right_face)"
                />
                {/* Bottom Shadow Facet */}
                <path
                  d="M5.2 23.6L16 18.2L26.8 23.6L16 25.2L5.2 23.6Z"
                  fill="url(#prism_base_face)"
                />

                {/* Crisp Specular Ridges */}
                <path
                  d="M16 4.5L5.2 23.6M16 4.5L26.8 23.6M16 4.5V18.2"
                  stroke="url(#prism_edge_hi)"
                  strokeWidth="0.85"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M5.2 23.6L16 18.2L26.8 23.6"
                  stroke="rgba(17,196,212,0.45)"
                  strokeWidth="0.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />

                {/* Apex Micro Starlight */}
                <circle cx="16" cy="4.8" r="1.2" fill="#e6fcff" />
              </svg>
            </button>
          </div>
        </div>

        <div className="text-center leading-none">
          <div className="text-[11px] font-semibold font-serif text-primary drop-shadow-[0_0_10px_rgba(17,196,212,0.45)]">记录饮食</div>
          <div className="mt-0.5 text-[8px] font-medium tracking-[0.08em] text-white/50">拍照 · 相册</div>
        </div>
      </div>
    </nav>
  );
};

export default BottomNav;
