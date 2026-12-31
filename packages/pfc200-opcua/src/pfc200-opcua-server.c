/* SPDX-License-Identifier: GPL-2.0-only
 *
 * OPC UA server for pfc200web/opcua.py, on top of open62541 (MPL-2.0).
 *
 * It knows nothing about the controller and opens no files: it is told what to show by lines on stdin, and asks on
 * stdout before it accepts a write, a login or a client certificate. Fields are separated by tabs.
 *
 *   in:  port N | name TEXT | uri TEXT | cert HEX | key HEX | none 0/1 | secure 0/1 | anon 0/1/2 (no, read, write) | go
 *        O id parent name              new folder
 *        V id parent name type w value new variable; type b, d (double), i (int64), u (uint16), s; w = 1: can be written
 *        S id value                    new value
 *        X id                          delete with everything below
 *        R number status               answer to a question: OPC UA status code in hex, 0 = yes
 *   out: ready | error TEXT | log TEXT | clients N
 *        W number id value | L number user(hex) password(hex) | C number certificate(hex)
 */
#include <open62541/plugin/accesscontrol_default.h>
#include <open62541/plugin/log.h>
#include <open62541/plugin/pki_default.h>
#include <open62541/server.h>
#include <open62541/server_config_default.h>
#include <errno.h>
#include <poll.h>
#include <search.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define FIELDS 8
#define NS 1

struct node { char *id; char type; bool writable; UA_Variant value; UA_DateTime time; };

static UA_Server *server;
static void *nodes;			/* tree of struct node, by id */
static int anonymous;
static volatile sig_atomic_t stop;
static char *buf;			/* input that is not worked on yet */
static size_t have, room;

static void on_signal(int s) { (void)s; stop = 1; }
static int by_id(const void *a, const void *b) { return strcmp(((const struct node *)a)->id, ((const struct node *)b)->id); }
static struct node *find(const char *id)
{
	struct node k = { .id = (char *)id }, **r = tfind(&k, &nodes, by_id);
	return r ? *r : NULL;
}

/* --- lines */
static bool fill(int timeout_ms)	/* false at the end of the input */
{
	struct pollfd p = { .fd = 0, .events = POLLIN };
	ssize_t n;

	if (poll(&p, 1, timeout_ms) <= 0) return true;
	if (room - have < 65536) {
		char *b = realloc(buf, room + 262144);
		if (!b) return false;
		buf = b; room += 262144;
	}
	n = read(0, buf + have, room - have - 1);
	if (n <= 0) return n < 0 && errno == EINTR;
	have += n;
	return true;
}

static void remove_line(char *line, size_t len)	/* len with the line end */
{
	memmove(line, line + len, buf + have - line - len); have -= len;
}

/* Ask a question that has already been written and wait for "R number status". Other lines stay in the buffer. */
static UA_StatusCode answer(unsigned number)
{
	char want[24]; time_t end = time(NULL) + 5; size_t n = snprintf(want, sizeof(want), "R\t%u\t", number);

	fflush(stdout);
	while (time(NULL) < end) {
		for (char *l = buf, *e; l && l < buf + have && (e = memchr(l, '\n', buf + have - l)); l = e + 1)
			if ((size_t)(e - l) > n && !memcmp(l, want, n)) {
				UA_StatusCode s = strtoul(l + n, NULL, 16);
				remove_line(l, e - l + 1);
				return s;
			}
		if (!fill(200)) break;
	}
	return UA_STATUSCODE_BADTIMEOUT;
}

static unsigned question(char kind) { static unsigned n; printf("%c\t%u\t", kind, ++n); return n; }
static void put_hex(const UA_ByteString *s) { for (size_t i = 0; i < s->length; i++) printf("%02x", s->data[i]); }
static UA_ByteString from_hex(const char *t)
{
	UA_ByteString r; size_t n = strlen(t) / 2; unsigned x;

	if (UA_ByteString_allocBuffer(&r, n)) return UA_BYTESTRING_NULL;
	for (size_t i = 0; i < n; i++) { if (sscanf(t + 2 * i, "%2x", &x) != 1) x = 0; r.data[i] = x; }
	return r;
}

/* --- what clients do */
static UA_StatusCode on_read(UA_Server *s, const UA_NodeId *sid, void *sctx, const UA_NodeId *id, void *ctx,
			     UA_Boolean stamp, const UA_NumericRange *range, UA_DataValue *out)
{
	struct node *n = ctx;
	(void)s; (void)sid; (void)sctx; (void)id;

	if (range) { out->hasStatus = true; out->status = UA_STATUSCODE_BADINDEXRANGEINVALID; return UA_STATUSCODE_GOOD; }
	UA_StatusCode r = UA_Variant_copy(&n->value, &out->value);
	if (r) return r;
	out->hasValue = true;
	if (stamp) { out->hasSourceTimestamp = true; out->sourceTimestamp = n->time; }
	return UA_STATUSCODE_GOOD;
}

static bool is_anonymous(UA_Server *s, const UA_NodeId *session)
{
	UA_String user = UA_STRING_NULL;	/* a view into the session, not a copy */

	return UA_Server_getSessionAttribute_scalar(s, session, UA_QUALIFIEDNAME(0, "clientUserId"), &UA_TYPES[UA_TYPES_STRING], &user) || !user.length;
}

static void put_value(const UA_Variant *v, char type)
{
	switch (type) {
	case 'b': printf("%d", *(UA_Boolean *)v->data); break;
	case 'd': printf("%.17g", *(UA_Double *)v->data); break;
	case 'i': printf("%lld", (long long)*(UA_Int64 *)v->data); break;
	case 'u': printf("%u", *(UA_UInt16 *)v->data); break;
	default: {
		const UA_String *s = v->data;	/* no tabs and line ends: they separate fields and lines */
		for (size_t i = 0; i < s->length && i < 200; i++) putchar(s->data[i] < 32 ? ' ' : s->data[i]);
	} }
}

static UA_StatusCode on_write(UA_Server *s, const UA_NodeId *sid, void *sctx, const UA_NodeId *id, void *ctx,
			      const UA_NumericRange *range, const UA_DataValue *in)
{
	struct node *n = ctx;
	(void)sctx; (void)id;

	if (!n->writable) return UA_STATUSCODE_BADNOTWRITABLE;
	if (range) return UA_STATUSCODE_BADINDEXRANGEINVALID;
	if (anonymous < 2 && is_anonymous(s, sid)) return UA_STATUSCODE_BADUSERACCESSDENIED;
	if (!in->hasValue || in->value.type != n->value.type || !UA_Variant_isScalar(&in->value)) return UA_STATUSCODE_BADTYPEMISMATCH;
	unsigned q = question('W');
	printf("%s\t", n->id); put_value(&in->value, n->type); putchar('\n');
	return answer(q);
}

static UA_StatusCode on_login(const UA_String *user, const UA_ByteString *password, size_t n, const UA_UsernamePasswordLogin *l, void **sctx, void *ctx)
{
	(void)n; (void)l; (void)sctx; (void)ctx;
	unsigned q = question('L');
	put_hex(user); putchar('\t'); put_hex(password); putchar('\n');
	return answer(q);
}

static UA_StatusCode on_certificate(const UA_CertificateVerification *cv, const UA_ByteString *c)
{
	(void)cv;
	if (!c->length || c->length > 65536) return UA_STATUSCODE_BADCERTIFICATEINVALID;
	unsigned q = question('C');
	put_hex(c); putchar('\n');
	return answer(q);
}

static UA_Boolean no_add(UA_Server *s, UA_AccessControl *a, const UA_NodeId *i, void *c, const UA_AddNodesItem *x) { (void)s; (void)a; (void)i; (void)c; (void)x; return false; }
static UA_Boolean no_add_ref(UA_Server *s, UA_AccessControl *a, const UA_NodeId *i, void *c, const UA_AddReferencesItem *x) { (void)s; (void)a; (void)i; (void)c; (void)x; return false; }
static UA_Boolean no_delete(UA_Server *s, UA_AccessControl *a, const UA_NodeId *i, void *c, const UA_DeleteNodesItem *x) { (void)s; (void)a; (void)i; (void)c; (void)x; return false; }
static UA_Boolean no_delete_ref(UA_Server *s, UA_AccessControl *a, const UA_NodeId *i, void *c, const UA_DeleteReferencesItem *x) { (void)s; (void)a; (void)i; (void)c; (void)x; return false; }

static void on_log(void *ctx, UA_LogLevel level, UA_LogCategory cat, const char *msg, va_list args)
{
	char t[600];
	(void)ctx; (void)cat;

	if (level < UA_LOGLEVEL_WARNING) return;
	vsnprintf(t, sizeof(t), msg, args);
	/* The first is about the time before we set ours. The second comes with every subscription, because clients must not add nodes. */
	if (strstr(t, "Unconfigured AccessControl") || strstr(t, "subscription diagnostics")) return;
	for (char *c = t; *c; c++) if ((unsigned char)*c < 32) *c = ' ';
	printf("log\t%s\n", t);
}
static UA_Logger logger = { on_log, NULL, NULL };

/* --- nodes */
static UA_StatusCode set_value(struct node *n, const char *t)
{
	UA_Variant v; UA_StatusCode r = UA_STATUSCODE_BADTYPEMISMATCH;

	UA_Variant_init(&v);
	switch (n->type) {
	case 'b': { UA_Boolean x = *t == '1'; r = UA_Variant_setScalarCopy(&v, &x, &UA_TYPES[UA_TYPES_BOOLEAN]); break; }
	case 'd': { UA_Double x = strtod(t, NULL); r = UA_Variant_setScalarCopy(&v, &x, &UA_TYPES[UA_TYPES_DOUBLE]); break; }
	case 'i': { UA_Int64 x = strtoll(t, NULL, 10); r = UA_Variant_setScalarCopy(&v, &x, &UA_TYPES[UA_TYPES_INT64]); break; }
	case 'u': { UA_UInt16 x = strtoul(t, NULL, 10); r = UA_Variant_setScalarCopy(&v, &x, &UA_TYPES[UA_TYPES_UINT16]); break; }
	case 's': { UA_String x = UA_STRING((char *)t); r = UA_Variant_setScalarCopy(&v, &x, &UA_TYPES[UA_TYPES_STRING]); break; }
	}
	if (r) return r;
	UA_Variant_clear(&n->value); n->value = v; n->time = UA_DateTime_now();
	return UA_STATUSCODE_GOOD;
}

static void drop(struct node *n) { UA_Variant_clear(&n->value); free(n->id); free(n); }

static void complain(const char *what, const char *id, UA_StatusCode r) { if (r) printf("log\t%s %s: %s\n", what, id, UA_StatusCode_name(r)); }

static void add(char **f, bool variable)
{
	UA_NodeId id = UA_NODEID_STRING(NS, f[1]), parent = *f[2] ? UA_NODEID_STRING(NS, f[2]) : UA_NODEID_NUMERIC(0, UA_NS0ID_OBJECTSFOLDER);
	UA_QualifiedName name = UA_QUALIFIEDNAME(NS, f[3]);
	UA_StatusCode r;

	if (!variable) {
		UA_ObjectAttributes a = UA_ObjectAttributes_default;
		a.displayName = UA_LOCALIZEDTEXT("", f[3]);
		r = UA_Server_addObjectNode(server, id, parent, UA_NODEID_NUMERIC(0, UA_NS0ID_ORGANIZES), name, UA_NODEID_NUMERIC(0, UA_NS0ID_FOLDERTYPE), a, NULL, NULL);
		complain("add", f[1], r);
		return;
	}
	struct node *n = calloc(1, sizeof(*n));
	if (!n || !(n->id = strdup(f[1])) || find(f[1])) { if (n) { free(n->id); free(n); } return; }
	n->type = *f[4]; n->writable = *f[5] == '1';
	if ((r = set_value(n, f[6]))) { complain("value", f[1], r); drop(n); return; }
	UA_VariableAttributes a = UA_VariableAttributes_default;
	a.displayName = UA_LOCALIZEDTEXT("", f[3]); a.dataType = n->value.type->typeId; a.valueRank = UA_VALUERANK_SCALAR;
	a.accessLevel = UA_ACCESSLEVELMASK_READ | (n->writable ? UA_ACCESSLEVELMASK_WRITE : 0); a.minimumSamplingInterval = 50;
	UA_DataSource src = { on_read, on_write };
	r = UA_Server_addDataSourceVariableNode(server, id, parent, UA_NODEID_NUMERIC(0, UA_NS0ID_ORGANIZES), name,
						UA_NODEID_NUMERIC(0, UA_NS0ID_BASEDATAVARIABLETYPE), a, src, n, NULL);
	complain("add", f[1], r);
	if (r) drop(n); else tsearch(n, &nodes, by_id);
}

static const char *prefix; static size_t prefix_len; static struct node *victim;
static void below(const void *p, VISIT v, int depth)
{
	struct node *n = *(struct node **)p;
	(void)depth;
	if ((v == postorder || v == leaf) && !strncmp(n->id, prefix, prefix_len) && (!n->id[prefix_len] || n->id[prefix_len] == '/')) victim = n;
}
static void delete(const char *id)
{
	/* Clients see the variables disappear first, then the folder. The folders between are found by browsing. */
	prefix = id; prefix_len = strlen(id);
	for (;;) {
		victim = NULL; twalk(nodes, below);
		if (!victim) break;
		UA_Server_deleteNode(server, UA_NODEID_STRING(NS, victim->id), true);
		tdelete(victim, &nodes, by_id); drop(victim);
	}
	UA_BrowseDescription b; UA_BrowseDescription_init(&b);
	b.nodeId = UA_NODEID_STRING(NS, (char *)id); b.browseDirection = UA_BROWSEDIRECTION_FORWARD; b.includeSubtypes = true;
	b.referenceTypeId = UA_NODEID_NUMERIC(0, UA_NS0ID_ORGANIZES);
	UA_BrowseResult r = UA_Server_browse(server, 0, &b);
	for (size_t i = 0; i < r.referencesSize; i++) UA_Server_deleteNode(server, r.references[i].nodeId.nodeId, true);
	UA_BrowseResult_clear(&r);
	UA_Server_deleteNode(server, UA_NODEID_STRING(NS, (char *)id), true);
}

static int split(char *l, char **f)
{
	int n = 0;
	for (int i = 0; i < FIELDS; i++) f[i] = "";
	while (n < FIELDS) { f[n++] = l; l = strchr(l, '\t'); if (!l) break; *l++ = 0; }
	return n;
}

static char *take_line(void)		/* the caller frees it */
{
	char *e = have ? memchr(buf, '\n', have) : NULL, *l;
	if (!e) return NULL;
	l = strndup(buf, e - buf); remove_line(buf, e - buf + 1);
	return l;
}

/* --- setting up */
static int fail(const char *what, UA_StatusCode r) { printf("error\t%s%s%s\n", what, r ? ": " : "", r ? UA_StatusCode_name(r) : ""); return 1; }

static int setup(void)
{
	int port = 4840, none = 1, secure = 0; char *f[FIELDS], *l, name[200] = "PFC200", uri[300] = "urn:pfc200";
	UA_ByteString cert = UA_BYTESTRING_NULL, key = UA_BYTESTRING_NULL; UA_StatusCode r;

	for (;;) {
		if (!(l = take_line())) { if (!fill(1000) || stop) return 1; continue; }
		split(l, f);
		if (!strcmp(f[0], "go")) { free(l); break; }
		if (!strcmp(f[0], "port")) port = atoi(f[1]);
		if (!strcmp(f[0], "none")) none = atoi(f[1]);
		if (!strcmp(f[0], "secure")) secure = atoi(f[1]);
		if (!strcmp(f[0], "anon")) anonymous = atoi(f[1]);
		if (!strcmp(f[0], "name")) snprintf(name, sizeof(name), "%s", f[1]);
		if (!strcmp(f[0], "uri")) snprintf(uri, sizeof(uri), "%s", f[1]);
		if (!strcmp(f[0], "cert")) cert = from_hex(f[1]);
		if (!strcmp(f[0], "key")) key = from_hex(f[1]);
		explicit_bzero(l, strlen(l)); free(l);
	}
	UA_ServerConfig c; memset(&c, 0, sizeof(c)); c.logging = &logger;
	if ((r = UA_ServerConfig_setBasics_withPort(&c, port))) return fail("settings", r);
	UA_CertificateVerification_AcceptAll(&c.secureChannelPKI); c.secureChannelPKI.verifyCertificate = on_certificate;
	UA_CertificateVerification_AcceptAll(&c.sessionPKI); c.sessionPKI.verifyCertificate = on_certificate;
	/* always there, because clients look for the endpoints without encryption */
	if ((r = UA_ServerConfig_addSecurityPolicyNone(&c, &cert))) return fail("policy None", r);
	c.securityPolicyNoneDiscoveryOnly = !none;
	const char *token = "http://opcfoundation.org/UA/SecurityPolicy#None";
	if (none && (r = UA_ServerConfig_addEndpoint(&c, UA_STRING((char *)token), UA_MESSAGESECURITYMODE_NONE))) return fail("endpoint", r);
	if (cert.length) {
		/* Also without encrypted endpoints: passwords are then encrypted with it. Old policies with SHA-1 are left out. */
		if ((r = UA_ServerConfig_addSecurityPolicyBasic256Sha256(&c, &cert, &key)) || (r = UA_ServerConfig_addSecurityPolicyAes128Sha256RsaOaep(&c, &cert, &key)) ||
		    (r = UA_ServerConfig_addSecurityPolicyAes256Sha256RsaPss(&c, &cert, &key))) return fail("certificate", r);
		token = "http://opcfoundation.org/UA/SecurityPolicy#Basic256Sha256";
		for (size_t i = 1; secure && i < c.securityPoliciesSize; i++)
			for (int m = UA_MESSAGESECURITYMODE_SIGN; m <= UA_MESSAGESECURITYMODE_SIGNANDENCRYPT; m++)
				if ((r = UA_ServerConfig_addEndpoint(&c, c.securityPolicies[i].policyUri, m))) return fail("endpoint", r);
	}
	UA_UsernamePasswordLogin dummy = { UA_STRING_STATIC(""), UA_STRING_STATIC("") };	/* offers the login; on_login decides */
	UA_ByteString policy = UA_STRING((char *)token);
	if ((r = UA_AccessControl_defaultWithLoginCallback(&c, anonymous > 0, &policy, cert.length ? 1 : 0, &dummy, on_login, NULL))) return fail("access control", r);
	c.accessControl.allowAddNode = no_add; c.accessControl.allowAddReference = no_add_ref; c.accessControl.allowDeleteNode = no_delete; c.accessControl.allowDeleteReference = no_delete_ref;
	UA_String_clear(&c.applicationDescription.applicationUri); c.applicationDescription.applicationUri = UA_STRING_ALLOC(uri);
	UA_LocalizedText_clear(&c.applicationDescription.applicationName); c.applicationDescription.applicationName = UA_LOCALIZEDTEXT_ALLOC("", name);
	for (size_t i = 0; i < c.endpointsSize; i++) {
		UA_ApplicationDescription_clear(&c.endpoints[i].server);
		UA_ApplicationDescription_copy(&c.applicationDescription, &c.endpoints[i].server);
	}
	c.maxSessions = 20; c.maxSecureChannels = 40;
	UA_ByteString_memZero(&key); UA_ByteString_clear(&key); UA_ByteString_clear(&cert);
	server = UA_Server_newWithConfig(&c);
	if (!server) return fail("server", 0);
	if ((r = UA_Server_run_startup(server))) return fail("start", r);
	return 0;
}

int main(void)
{
	char *l, *f[FIELDS]; size_t clients = (size_t)-1;

	signal(SIGTERM, on_signal); signal(SIGINT, SIG_IGN); signal(SIGPIPE, SIG_IGN);
	if (setup()) { fflush(stdout); return 1; }
	printf("ready\n"); fflush(stdout);
	while (!stop) {
		UA_Server_run_iterate(server, false);
		if (!fill(10)) break;		/* the Python side is gone */
		while ((l = take_line())) {
			struct node *n;
			split(l, f);
			if (*f[0] == 'O') add(f, false);
			else if (*f[0] == 'V') add(f, true);
			else if (*f[0] == 'X') delete(f[1]);
			else if (*f[0] == 'S' && (n = find(f[1]))) set_value(n, f[2]);
			free(l);
		}
		UA_ServerStatistics s = UA_Server_getStatistics(server);
		if (s.ss.currentSessionCount != clients) { clients = s.ss.currentSessionCount; printf("clients\t%zu\n", clients); }
		fflush(stdout);
		if (ferror(stdout)) break;
	}
	UA_Server_run_shutdown(server);
	UA_Server_delete(server);
	return 0;
}
