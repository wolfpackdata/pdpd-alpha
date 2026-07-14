# 02 — External Source Context

| | |
|---|---|
| **Loom** | _not captured — add the link_ |
| **Recorded** | 2026-07-14 |
| **Duration** | ~11 min |
| **Raw artifact** | [`02-external-source-context.srt`](02-external-source-context.srt) — the Loom export, byte-for-byte |
| **Summarized in** | [`../summaries/02-external-source-context.md`](../summaries/02-external-source-context.md) |

<!--
  Verbatim. The body below is the SRT's caption text, unchanged — no typo fixes, no
  de-umming, no reordering. The only transformation is mechanical: cue numbers and
  timecode ranges were folded into a **[mm:ss]** anchor every ~30 seconds so downstream
  docs can cite a position. Speech-recognition errors are preserved and are interpreted
  in the summary, never here.
-->

---

**[00:00]** Okay, this transcript is to describe a feature that's not yet in the planning document. And this is for paid subscriptions only. And what this does is for a given PDP that is being worked on, the user can

**[00:31]** connect one or two URLs from the Internet it. where there is catalog data for that product they're on. For example, it could link to a manufacturer's website,

**[01:04]** and it could link to a catalog PDF that is hosted by the manufacturer. manufacturer or hosted by the user on their own back end in their company. There's also an upload catalog feature

**[01:34]** that I'm considering, but I kind of want to keep Keep it all on the internet. And think that uploading some catalog is a thing of the past, but I want to note it in here because upload catalog is very user-friendly for a huge portion of the market whose catalogs rarely change,

**[02:01]** and they like to use that as a source of truth, and I don't want to exclude them. So how this feature works is it's specific context for working with that one PDP they've connected it with, and then our AI asks

**[02:34]** what data from those sources they would like to relate to the PDP. And the suggested related relationships are part number and inclusions and exclusions, special cases. Such as this fits or this doesn't fit, that's very, uh, common in technical e-commerce such as automotive, electronics.

**[03:01]** And look for metadata that is on the manufacturer catalog but not represented on the PDP. Such as specifications, dimensions, you know, metadata that would be contained in bullets or a table. In general, we're looking for the customer to add,

**[03:30]** let's say, one or two fields at a time. I think the really common application for this is part number as it relates to what it fits for the electronics world, the music audio world, automotive. of this covers superseding, and it also covers, you know, the outdoors market.

**[04:00]** And adventure market where, as products are tested, there are certain caveats and special details added, you know, that the manufacturer want added to their product description. And that's the point of making this connection, is you can just prompt PDPD to, you know,

**[04:31]** flesh out my description with all of the manufacturer's details. And then they have told PDPD which of the URL sources they provided is the manufacturer. Now that's the live real-time function of the external source context feature. But where it gets really tasty is they can make that a scheduled update.

**[05:04]** So once they make that link to say find part number at this manufacturer's website and that part number is this product page on my site, they can make a schedule, uh, uhm, our agent will look every month if they want, or every three months, or whatever cadence they want, uh, to keep that product page up to date.

**[05:36]** And how that will work is, our agent will run on the schedule it's been told, and if it detects an update, it's going to, uhm, create a draft of that updated page, and notify that account that an update has been detected.

**[06:00]** and then a user has to go in and look at the update and approve the diff, and publish it themselves, or publish it in bulk after bulk approving. So, it's common that a manufacturer might supersede or update dozens, uhm, or, or several part numbers all in one quarter, and so it's not a. Uncommon if suddenly that many pages, there are, all of those are detected,

**[06:31]** and, uhm, the user would see a notification from the manufacturer that things are being updated, and then a notification from PDPD that those changes are detected and ready to push, and all that's really changing usually is a part number. Everything else is staying the same. And so the update that PDPD does, PDPD does, is just say, somewhere in the description body, previous part numbers, and list the old part number,

**[07:00]** and then fill the, the part number, uh, wherever it exists, with the new one it detects. And that's a very specific use case, and I think the most relatable in the technical world, uhm, industries, e-commerce industries, where superseding and discontinuation is a huge part of, of the game. Uhm,

**[07:30]** other ways that this would be useful is for a new store, who is just launching entirely new uh, brands, and filling out the PDPs, uhm, to their custom specs. They can add that brand as a source, and, uhm, instead of using some sort of flat file system, or, or, uhm, Gen Gen AI one by one, they can teach one page.

**[08:01]** that link. And then, somehow, which I don't know, and I need Claude's help researching, is then, after that link is made on one page, I want it easy to apply that link to a whole group of pages that it applies to. For example, if you sell the brand Yamaha on your site, and you work on one PDP, and you link it to Yamaha.com,

**[08:30]** I now want the part number on all Yamaha traced. How do I then tell PDP that, I guess it's a bulk action, to apply a source to other listings? brand or by URL contents or title contents, um,

**[09:00]** and then our judge would run to make sure that that source was actually relevant to that page. Um, and so let's wrap the pricing around this. I think, you know, it would not be, reasonable to charge the client every time the agent checks for a change. Um, I think they'll automatically be paying more because the change will be something they have to publish.

**[09:33]** And so, um, pricing for the additional context, oh, I think it should just be an add-on to the subscription instead of use-based. So, um, yeah, because it ends up that they need to pay per, uh, post anyway. So I don't want to charge them for the, the agent running to,

**[10:01]** see if there's a change and maybe they don't use the change. So I don't want them to pay for something they don't use, um, but per-use. It's, it's hard to defend and it's, it's, uh, messy bookkeeping. So instead, uh, the, there's going to be an add-on to the subscription per seat, uh, for the context, you know, internet, internet context feature. And that add-on price

**[10:30]** is going to be $10 per seat. Um, except with tier three, we're going to include this feature with tier three, uh, which is justifies that higher price for tier three even more. Okay.

**[11:00]** That, um, sums it up for this transcript and we'll work and iterate on the summary of this next.
