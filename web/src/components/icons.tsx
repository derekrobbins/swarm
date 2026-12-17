import type { SVGProps } from "react"

/** The UI's icons as inline SVG, drawn on a 24-unit grid in the current colour. No icon library. */

type IconProps = SVGProps<SVGSVGElement>

function Svg({ children, ...props }: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {children}
    </svg>
  )
}

export function CheckIcon(props: IconProps) {
  return <Svg {...props}><path d="M20 6 9 17l-5-5" /></Svg>
}

export function XIcon(props: IconProps) {
  return <Svg {...props}><path d="M18 6 6 18M6 6l12 12" /></Svg>
}

export function ChevronDownIcon(props: IconProps) {
  return <Svg {...props}><path d="m6 9 6 6 6-6" /></Svg>
}

export function ChevronUpIcon(props: IconProps) {
  return <Svg {...props}><path d="m18 15-6-6-6 6" /></Svg>
}

export function ChevronRightIcon(props: IconProps) {
  return <Svg {...props}><path d="m9 18 6-6-6-6" /></Svg>
}

export function CircleCheckIcon(props: IconProps) {
  return <Svg {...props}><circle cx="12" cy="12" r="10" /><path d="m9 12 2 2 4-4" /></Svg>
}

export function InfoIcon(props: IconProps) {
  return <Svg {...props}><circle cx="12" cy="12" r="10" /><path d="M12 16v-4M12 8h.01" /></Svg>
}

export function TriangleAlertIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9v4M12 17h.01" />
    </Svg>
  )
}

export function OctagonXIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M7.9 2h8.2L22 7.9v8.2L16.1 22H7.9L2 16.1V7.9Z" />
      <path d="m15 9-6 6M9 9l6 6" />
    </Svg>
  )
}

export function Loader2Icon(props: IconProps) {
  return <Svg {...props}><path d="M21 12a9 9 0 1 1-6.2-8.6" /></Svg>
}

export function MenuIcon(props: IconProps) {
  return <Svg {...props}><path d="M4 6h16M4 12h16M4 18h16" /></Svg>
}

export function ActivityIcon(props: IconProps) {
  return <Svg {...props}><path d="M22 12h-4l-3 9L9 3l-3 9H2" /></Svg>
}

/** Swarm's mark: a small cluster of cells. */
export function SwarmMark(props: IconProps) {
  return (
    <Svg strokeWidth="1.75" {...props}>
      <path d="M12 2.5 16 4.75v4.5L12 11.5 8 9.25v-4.5Z" />
      <path d="M7.5 12.5 11.5 14.75v4.5L7.5 21.5 3.5 19.25v-4.5Z" />
      <path d="M16.5 12.5 20.5 14.75v4.5L16.5 21.5 12.5 19.25v-4.5Z" />
    </Svg>
  )
}
