---
package: core
load-when:
  - prompt: '(?i)\bslack\b'
---
# Messaging

Writing messages for Slack and other chat tools.

## Write a Slack draft for pasting in Markdown, not Slack's API markup

Slack's `<https://url|text>` links and `<@U123|name>` mentions render only in a message sent through the
API. Pasted into Slack's message editor, they show as literal text. So a draft that Caleb will paste
himself, or paste into an edit of an existing message, uses Markdown links (`[text](url)`, which the
editor renders) and plain `@name` mentions. Keep the API markup for messages you post with the Slack
tool. The Slack tool can post but not edit or delete a message, so updating a post in place is a paste
by Caleb.
