# 01 — Vision & Core Concept

| | |
|---|---|
| **Loom** | _not captured — add the link_ |
| **Recorded** | 2026-07-13 |
| **Duration** | ~25 min |
| **Raw artifact** | [`01-vision-and-core-concept.srt`](01-vision-and-core-concept.srt) — the Loom export, byte-for-byte |
| **Summarized in** | [`../summaries/01-vision-and-core-concept.md`](../summaries/01-vision-and-core-concept.md) |

<!--
  Verbatim. The body below is the SRT's caption text, unchanged — no typo fixes, no
  de-umming, no reordering. The only transformation is mechanical: cue numbers and
  timecode ranges were folded into a **[mm:ss]** anchor every ~30 seconds so downstream
  docs can cite a position. Speech-recognition errors are preserved and are interpreted
  in the summary, never here.
-->

---

**[00:00]** Okay, we are going to do the stream-of-consciousness planning of PDPD.ai. This is a cloud architecture project that I am going to line up with my studying for the CCAF. But that is a secondary thing, the primary thing is building the PDPD application.

**[00:30]** And so, what does the app do? This is a tool for e-commerce businesses, founders, operators, and the end-user is going to be a lot of front-line people who currently manually edit e-commerce content. description pages, that's where the name comes from, PDP meaning Product Description Page, and the trailing D, we're still going to figure out later what that D stands for. Uhm, it will stand for many things and be part of the

**[01:03]** marketing. But the core thing is this tool helps make amazing PDP pages. For an e-commerce site, the idea is to eliminate the tedious manual work of making excellent descriptions and bring more human creativity to the task instead of the tedious data entry involved. we're going to support the three

**[01:36]** big e-commerce platforms, Shopify, WooCommerce, and BigCommerce. We are not going to support Magento and custom sites because they will do this kind of thing on their own. There are many features which I'm going to have Claude break into primary and secondary because he'll do a better job than me. So, let's just start with what the features are. Uhm, one basic feature is to enter a site to get its CSS

**[02:10]** file or styling. And there will be the way of entering a URL, so you can go and Claude will figure out, or the application will figure out the CSS by writing it running a Claude agent that is taught how to learn a CSS and write a new one, uhm, that will be used inside of PDP for, uh, producing the new, uh, descriptions,

**[02:42]** description HTML files. So, the other way, other than putting in a URL for a site, frontend, you can, uh, upload your own file, your own website's, uhm, CSS from your, from a local path and read that in. And that way you know that PDPD is getting exactly your site. And then I want to offer a

**[03:12]** convenient way to connect directly to the platform via API so you can sign into your Shopify store, give it access, sign into your BigCommerce or your WooCommerce store right from inside PDPD and give it read access, read access only, and then that connector will read the CSS of the file and that's a very easy fail-safe way to get exactly the site's styling, uhm,

**[03:43]** once that CSS is loaded as a setting into PDPD then you can, uhm, PDPD is going to read the site map of that site to learn and how to navigate it. So that will be another agent. Or skill set, uhm, that is called in PDPD to learn the site it's been connected to. Mainly, it's just going to learn it for context and to

**[04:13]** know where PDP files live in what subfolder of the domain. Because that's where the work is going to occur. Uhm, so then the user would say connect to Shopify or upload, uhm, their CSS from Shopify and then they want to work on one of their PDPs to start. And what does it mean to work on a PDP inside of PDPD?

**[04:45]** your goal as the user is to improve something. Think about the experience of that PDPD, sorry, of that product description page. For example, maybe it's just a lot of text and you want to see more bullet points and tables. Maybe you only have one product image and you want to add more to give more context to what the product does. Maybe you want to build a graphic that explains the product in some sort of flow where,

**[05:17]** where the product fits in a workflow, for example. Uhm, maybe you want to add new tabs to your description so you can put things like specifications and see how that works. Uhm, that's the general most basic. way you're going to use PDPD is connect to one PDP page on your site and then inside PDPD you'll use a natural language prompt to say what you want to do.

**[05:49]** Here's what a prompt might sound like. I want the text on this page made more conversational. I want anything about the specification. I want and part numbers made into an easily readable table at the top of the description. And I don't want too much lingo or salesy lingo in it. I want it to be a, uh, outdoorsy, mountain-like tone, which goes with my outdoor brand. And that's the end of that

**[06:22]** very basic prompt that I will make a cluttered text only description into something more organized and readable for both human and AI on their site. And so PDPD will read that prompt, run the skills that we create for, uh, the AI engine to then start. Uh, create a new PDPD option for the user

**[06:53]** for just that one page and using the CSS that's been loaded, the user can see a side by side, either left panel, right panel or a carousel to see the before and the after rendered right inside of PDPD. Uhm, and, so they are not pushing to their site yet, they're just completely in a safe sandbox seeing a before and after and then they're able to use natural language to iterate on that option and

**[07:27]** they, that can either overwrite the first option or just like the usual natural language, it becomes conversational and they can look at option one, option two, do option three as they iterate through. There's an interface so they can upload content. That content will first go to the sandbox such as another view of the product or a close-up or an infographic that they upload. Anything at all can be uploaded, uhm, and then when When something is uploaded,

**[07:59]** there can be a prompt given to the user to say, uhm, you know, asset saved, where would you like to put this on the PDP you're working on, or would you just like to store it for later? And then the user can reply, put it in the main image carousel or put it in the, uh, description body where you think is necessary or something else that's specific to their theme. That

**[08:30]** is the most basic function of editing a PDP within the sandbox of PDPD's web app and not touching the user's site. Once the user finds a layout that they like, there's a new agent that judges their final product versus the thing they put in and makes sure that it contains everything that the input had as far as technical backend that wouldn't be,

**[09:03]** uh, lost on the update. This still requires R&D and a lot of testing in order to make sure that the user's new version can be pushed to their site without any damage to the page. And so let's talk about that push to the site. When it's pushing new information to the site, we are not ever creating a new page on that user's site across any platform.

**[09:33]** That is a hard constraint for any post-traumatic post actions to those websites. We are never, ever going to create a new page. That is something completely in the user's hands within their own platform and a safety net for PDPD to not create empty, not pointed to, loose end pages that are bad for SEO and bad for their advertising connections. What we do on the post is send API calls

**[10:06]** to individual properties or variables on the platform. In Shopify, this would be the description field or whatever the user has set their description field to be. It could be a meta field. In Shopify, it's usually either, a meta field or the built-in description field. Uhm, I don't know how BigCommerce and WooCommerce would be different, but it's probably very similar.

**[10:36]** We're either going to post the user's changes just to that description field or a meta field they point us to and not touch anything else. Uhm, as an additional feature, I would like to, to propose SEO descriptions after the user's final version of their new PDP. We say, would you like to generate SEO content for this? And then we propose it to them. And that's another field that we can push to the platform. Again,

**[11:08]** that's just a specific field, so it doesn't interfere with the other back-end code that might be required. Running. Speaking of back-end code, as part of the, uhm, terms of use with the user, when they say that they want to post to their site, uhm, they are going to be given terms that allow PDPD to read that page an entire page. Uh,

**[11:39]** and that way we have a, uhm, a source of truth before any changes are pushed to this, to their site. Why this is so important is there might be custom code on that PDPD that interfaces with third-party apps they run on their site and advertising that they run on their site. It's absolutely crucial. It's crucial that PDPD not interfere with that code or it is just brutal for the client and

**[12:10]** we, we will get terrible reviews and we will break sites. So, it's a crucial element that we read in the existing page. So, before we post and after we post. We're comparing the changes, the diff, against what the user provided and have paper trails so we can always revert. Okay, that leads into the next feature. This is version control. Related to that last point where the user can

**[12:42]** always undo and go back. I want to set up a github-like version control on every piece of PDP that the customer uses. Uh, the tool to edit. And so, they can see the version that they sent us that has never been touched by PDP and any iteration that they've published. We don't necessarily need to save every iteration that they do interfacing with the natural language.

**[13:13]** But I do want to save any version that they post to their site. As an additional awesome feature this will unlock is the customer can A-B version against a current version. So they can prove that their changes were meaningful by tracking things like conversion revenue over past two thirty, revenue over past ninety, traffic, uhm,

**[13:43]** click-through rate, and easily set up mark one version that, like their first version as A, and mark another version in the change history as B and then have an A-B testing. platform that either we interface with or that is part of PDP. I am not sure if A-B testing should be in scope. It depends how complex it

**[14:16]** would be, I think, to set up an, a simple A-B test. Using the platform's built-in metrics would be quite simple. Bye. But not very good. So, I kind of think running the A-B test is, is out of scope, but we can, uh, set the data up for another A-B testing platform to easily use multiple versions from within

**[14:46]** PEP. How to host the alternate versions will have to be written into this plan, uh, but we're not reinventing Uhm, an additional feature that I want to explore is the ability for the user to post their changes to a preview site or a sandbox installation. Instead of directly to their site, I think for bigger companies to

**[15:18]** use PDPD, they will want to post to a preview site. I know Shopify offers this functionality, uhm, you can set up test sites, multiple test sites. We want that to be a very frictionless option that they can just choose a test site from within PDP. And make sure that it's posting to that. And if they're just using PDPD as a web interface without any connection to their site, then they can paste in a test preview,

**[15:51]** a URL to a test site into PDPD and that will work fine. Uhm, we'll have to make sure if there's any, uhm, friction in using a test or preview site versus their live site that we document that well. Uhm, now let's talk about bulk handling of many PDPs.

**[16:21]** What we'll want to do is when a user wants to change, uhm, all PDPs in their catalog, or within a certain collection, or where all the URLs share something in common, or all the titles share something in common of all the PDPs, when they want to change many at once, we're going to use the workflow of approving one PDP

**[16:51]** that's been changed, and posted to the site. They have to apply the changes to one, to their live site, as a hard constraint, so that they then can make sure the one, the, the listing with the changes still completely works, Peace. And then they go into the bulk actions, and green light using that one page

**[17:25]** as evidence that this is what they want to do to the list that they've been provided. Uh, the, the, I'm sorry, the list that the user is providing. And so, say they want to bulk change 100 listings, that are all for, uhm, the same water gun, but just, uhm, different models and different sizes. But basically, they want to have a specification table at the top, some bullet points about features,

**[17:55]** and then some branding text, two paragraphs of branding text at the bottom. and they want to add some branding. into the carousel, uhm, that's the same for all 100. What the user would do is choose one out of that collection, iterate with their changes in the natural language, and then say, I approve these to be posted. That one page will go live on their site. We'll go onto the site and double check it, maybe add it to the

**[18:26]** column. Make sure images load, make sure the images are loading into their media library on their site. And then they go back into PDPD where their bulk action is queued, pending, evidence, and approval. What evidence is, is that one, the link to that one page. Uhm, they can either link it from within PDPD, or put in the URL from their site and say, I approve this, it looks good.

**[18:56]** Then Claude is going to run a set of agents that uses that as the source of truth, and applies the same logic to all the selected, uh, PDPs in the bulk action. And Claude is going to be smart enough to read in each of those PDPs in the bulk action first, and do a general check that the new formatting applies. And if it looks wildly different than the user's input,

**[19:26]** then it might flag that and not perform the action, and put it into a review-before-apply bucket for the user after. Otherwise, it's going to push those properties, or variables, that variables to the platform, um, without changing other things to the page. Uh, and at the end of the bulk action, spot check, um, let's say 10%, no more than 25 listings, uh, against the original to see that it matches up.

**[19:58]** And we're going to have to optimize model use and content. Reading, uh, so token use doesn't go out of control for these actions. Um, once the bulk action is done, it's reported to the user and they are prompted to look into any that were skipped due to a big content mismatch that could also flag to the user issues that they didn't know existed. Okay, moving farther down the list,

**[20:28]** once a user has updated a PDP, I want to start tracking metrics on it. And metrics very simply are traffic, revenue, and if the platform has a built-in conversion, I would like that. And really the top five KPIs that the platform can give us about that SKU. And we will, we will ask the user if they would like to track

**[20:58]** this and highly recommend it, because then they'll know the ROI of their work against this. And, ah, it's good business for PDP to track that so we know how much revenue is going through the pages that we've touched. Uhm, as well as be able to internally report rough ROI numbers as far as, ah, hours of users spent in the tool and how much revenue has been tracked against those pages. If we can get revenue,

**[21:30]** ah, of the page that they're editing before the edits, that's ideal. So we can show trailing 30. Trailing 90 and trailing 365 numbers for before PDP edits and then show those same KPIs on demand with percent changes over time, ah, so we can both internally prove the value of the tool and so the users can show their boss how much ROI they're getting with their PDP edits.

**[22:03]** That metric tracking is a key feature that has to be in scope from the beginning because it sets this apart from other tools out there and it leverages my knowledge of how to operate an e-commerce company from the P&L all the way down to the front line and it will really help the pitch Thank you very to founders, uhm, to adopt this tool and have their front line use it,

**[22:33]** knowing that they can pull reports to see, uhm, how much revenue and that percent change of revenue since using PDPD Over time, think of 10,000 SKUs being updated by a company using PDPD after a year, the data can be quite rich about those that were edited. And we can have more data science tools that run against

**[23:03]** that or even their entire catalog to show them pretty basic revenue, traffic, percent changes, and top 10 lists based on basic but very powerful. Uh, they're powerful because they're easy to understand and real-time, uh, without needing to do heavy statistics or have massive data models. We can always just query these reports from the platforms themselves to make sure the numbers they see in PDPD

**[23:35]** are, uhm, the exact same. All we're going to do is, is download them. Do math and populate those values in PDPD. We're not going to actually track that revenue data ourself in some difficult way. Uhm, okay, that was a lot for this first run. I think that's enough of a transcript for Claude to, uh, build a big question list for me and then get going on all the

**[24:07]** planning documents to include all of this. Uhm, the first round from this transcript is not going to include any tech stack decisions yet, although if what I've mentioned so far requires specific tech, that should be mentioned in the planning documents. For example, if I can use GIMP, to do the version tracking per account, uh, that would be great because I know GitHub and love it. Uhm, but if there's some other version control front end that's better,

**[24:39]** I will adopt that instead. So I'm going to sign off with this transcript and do another one, uh, tailored to Claude's questions. and about the test sites that we'll be using.
