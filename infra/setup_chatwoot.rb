# Configures a fresh Chatwoot v4.19.0 CE for TicketPilot (task A5; docs/chatwoot-integration.md
# "Setup"). Run by `make setup-chatwoot`:
#   bundle exec rails runner /ticketpilot/setup_chatwoot.rb
# Idempotent: a rerun updates the configs and the webhook and creates nothing twice. Secrets come
# from infra/.env and are never printed.

def env!(name)
  value = ENV.fetch(name, '').strip
  abort("setup_chatwoot: #{name} is not set (run `make up` to generate infra/.env)") if value.empty?
  value
end

LABEL_MAPPING = '/ticketpilot/label_mapping.yaml'.freeze
DEMO_INBOX = 'TicketPilot demo'.freeze
DEMO_MESSAGE = 'I was charged twice for order 1043, I want a refund'.freeze
WEBHOOK_EVENTS = %w[conversation_created conversation_updated conversation_status_changed message_created].freeze

tp_url = env!('TP_API_URL')
tp_token = env!('TP_API_TOKEN')

# 1. Installation configs live in the database: db:chatwoot_prepare seeds empty rows, and
#    GlobalConfigService then ignores environment variables (Spike 1).
{
  'CAPTAIN_OPENROUTER_DECISION_MODEL_ENDPOINT' => tp_url, # Chatwoot appends /v1/systemone (S1)
  'CAPTAIN_OPENROUTER_API_KEY' => tp_token,
  'CAPTAIN_OPEN_AI_ENDPOINT' => tp_url, # Chatwoot appends /v1 (S2, phase 3)
  'CAPTAIN_OPEN_AI_API_KEY' => tp_token
}.each do |name, value|
  config = InstallationConfig.find_or_initialize_by(name: name)
  config.value = value
  config.save!
end
GlobalConfig.clear_cache

# 2. Account and administrator, created the way the onboarding page does it.
email = env!('CHATWOOT_ADMIN_EMAIL')
account_name = env!('CHATWOOT_ACCOUNT_NAME')
user = User.find_by(email: email)
if user.nil?
  AccountBuilder.new(
    account_name: account_name,
    user_full_name: 'TicketPilot Admin',
    email: email,
    user_password: env!('CHATWOOT_ADMIN_PASSWORD'),
    super_admin: true,
    confirmed: true
  ).perform
  user = User.find_by!(email: email)
end
::Redis::Alfred.delete(::Redis::Alfred::CHATWOOT_INSTALLATION_ONBOARDING)
account = user.accounts.find_by!(name: account_name)

# 3. Label and priority suggestions call the S1 endpoint once the classifier is enabled.
account.enable_features!('captain_classifier')

# 4. Name-only labels from the same file tp-api reads (Chatwoot sends labels without descriptions).
labels = YAML.safe_load_file(LABEL_MAPPING).fetch('account_labels').keys
labels.each { |title| account.labels.find_or_create_by!(title: title) }

# 5. Account webhook (not the API inbox's URL), signed with TicketPilot's secret.
webhook = account.webhooks.find_or_initialize_by(url: env!('TP_WEBHOOK_URL'))
webhook.name = 'TicketPilot'
webhook.subscriptions = WEBHOOK_EVENTS
webhook.secret = env!('TP_WEBHOOK_SECRET')
webhook.save!

# 6. A demo inbox and conversation, so the suggest buttons can be tried at once.
inbox = account.inboxes.find_by(name: DEMO_INBOX)
if inbox.nil?
  channel = Channel::Api.create!(account: account)
  inbox = account.inboxes.create!(name: DEMO_INBOX, channel: channel)
end
InboxMember.find_or_create_by!(inbox: inbox, user: user)
contact = account.contacts.find_or_create_by!(email: 'demo.customer@example.com') { |c| c.name = 'Demo Customer' }
contact_inbox = ContactInbox.find_or_create_by!(contact: contact, inbox: inbox) { |ci| ci.source_id = SecureRandom.uuid }
conversation = inbox.conversations.first
if conversation.nil?
  conversation = Conversation.create!(account: account, inbox: inbox, contact: contact, contact_inbox: contact_inbox)
  conversation.messages.create!(account: account, inbox: inbox, message_type: :incoming, sender: contact, content: DEMO_MESSAGE)
end

puts 'setup_chatwoot: done'
puts "  S1 endpoint: #{tp_url}/v1/systemone"
puts "  account #{account.id} (#{account.name}), labels: #{labels.join(', ')}"
puts "  webhook: #{webhook.url} (#{webhook.subscriptions.join(', ')})"
puts "  demo conversation: #{ENV.fetch('FRONTEND_URL', 'http://localhost:3000')}/app/accounts/#{account.id}/conversations/#{conversation.display_id}"
puts "  login: #{email}; password in infra/.env (CHATWOOT_ADMIN_PASSWORD)"
