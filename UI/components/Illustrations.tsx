// Onboarding card art: Phosphor icons (MIT, https://phosphoricons.com), duotone weight, on a soft
// tinted circle so the cards keep their warm palette. Same names and props as before, so the quiz
// (OnboardingSurvey) didn't change. People icons are deliberately generic: no ages, genders or skin
// tones, since the household question must not suggest who belongs where.

import {
  BedIcon,
  BuildingApartmentIcon,
  BuildingsIcon,
  CatIcon,
  CouchIcon,
  DogIcon,
  HouseIcon,
  PawPrintIcon,
  SquaresFourIcon,
  UserIcon,
  UsersFourIcon,
  UsersIcon,
  UsersThreeIcon,
} from "@phosphor-icons/react/dist/ssr";
import type { Icon } from "@phosphor-icons/react";

type Name =
  | "one" | "two" | "three" | "four"
  | "noPet" | "cat" | "dog"
  | "apartment" | "house" | "condo" | "any"
  | "studio" | "bed1" | "bed2" | "bed3";

const SAGE = "#dfe5d2";
const SAND = "#efe6d2";
const ROSE = "#f2dcd9";

const ART: Record<Name, { icon: Icon; tint: string; badge?: string }> = {
  one: { icon: UserIcon, tint: SAGE },
  two: { icon: UsersIcon, tint: ROSE },
  three: { icon: UsersThreeIcon, tint: SAND },
  four: { icon: UsersFourIcon, tint: SAGE },
  noPet: { icon: PawPrintIcon, tint: SAND },
  cat: { icon: CatIcon, tint: SAND },
  dog: { icon: DogIcon, tint: SAGE },
  apartment: { icon: BuildingApartmentIcon, tint: SAND },
  house: { icon: HouseIcon, tint: ROSE },
  condo: { icon: BuildingsIcon, tint: SAGE },
  any: { icon: SquaresFourIcon, tint: SAND },
  studio: { icon: CouchIcon, tint: SAGE },
  bed1: { icon: BedIcon, tint: SAND, badge: "1" },
  bed2: { icon: BedIcon, tint: ROSE, badge: "2" },
  bed3: { icon: BedIcon, tint: SAGE, badge: "3+" },
};

export default function Illustration({ name, className = "" }: { name: Name; className?: string }) {
  const { icon: Glyph, tint, badge } = ART[name];
  return (
    <span aria-hidden className={`relative inline-grid place-items-center ${className}`}>
      <span className="grid aspect-square h-full place-items-center rounded-full" style={{ background: tint }}>
        <Glyph weight="duotone" color="var(--color-ink)" className="h-[58%] w-[58%]" />
      </span>
      {name === "noPet" && (
        // A clean diagonal "none" bar across the paw print.
        <span className="absolute top-1/2 left-1/2 h-[3px] w-[62%] -translate-x-1/2 -translate-y-1/2 -rotate-45 rounded-full bg-[var(--color-ink)]" />
      )}
      {badge && (
        <span className="absolute -top-0.5 right-[18%] grid h-6 min-w-6 place-items-center rounded-full bg-[var(--color-ink)] px-1.5 text-xs font-semibold text-paper">
          {badge}
        </span>
      )}
    </span>
  );
}

export type { Name as IllustrationName };
