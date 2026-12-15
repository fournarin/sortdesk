"use client"

// A small popover on Radix (MIT), styled like the tooltip and drawer: flat, 1px border, 6 px radius.
import * as PopoverPrimitives from "@radix-ui/react-popover"
import React from "react"
import { cx } from "@/lib/utils"

const Popover = PopoverPrimitives.Root
const PopoverTrigger = PopoverPrimitives.Trigger

const PopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitives.Content>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitives.Content>
>(({ className, sideOffset = 6, align = "end", ...props }, ref) => (
  <PopoverPrimitives.Portal>
    <PopoverPrimitives.Content
      ref={ref}
      sideOffset={sideOffset}
      align={align}
      className={cx(
        "z-50 rounded-md border border-line bg-raise p-3 text-[13px] text-ink shadow-md outline-none",
        "dark:shadow-none",
        "data-[side=bottom]:animate-slideDownAndFade data-[side=top]:animate-slideUpAndFade",
        className,
      )}
      {...props}
    />
  </PopoverPrimitives.Portal>
))
PopoverContent.displayName = "PopoverContent"

export { Popover, PopoverContent, PopoverTrigger }
