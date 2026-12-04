"""Conservative, explainable business-signal qualification; no patient lead collection."""
import re, datetime as dt
from urllib.parse import urlsplit, urlencode

SERVICES = {
 'Сколько': (r'сколько\s+рассылок|skolko\.online|skolko-rassylok', ('skolko.online','skolko-rassylok.ru')),
 'Медпуш Бот': (r'мед\s*пуш(?:\s*бот)?|medpushbot', ('medpushbot.ru',)),
 'KIT MED': (r'\bkit[\s-]*med\b|кит[\s-]*мед', ('kit-med.com',)),
 'МедЧат': (r'мед\s*чат|medchat', ('medchat.tech',)),
 'Reservi': (r'\breservi\b|резерви(?:руй)?', ('reservi.ru',)),
 'Medihost': (r'\bmedihost\b|медихост', ('medihost.ru',)),
 'Revvy': (r'\brevvy\b|ревви', ('revvy.ai','revvy.ru')),
 'Wazzup': (r'wazzup|ваззап', ('wazzup24.com','wazzup.ru')),
 'Забота 2.0': (r'забота\s*2[.,]0', ('zabota.tech',)),
 'LoyalMed': (r'loyalmed|лоялмед', ('loyalmed.ru',)),
 'MedPulse': (r'medpulse|медпульс', ()),
 'Say Say': (r'\bsay[ -]say\b', ()),
 'Chat2Desk': (r'chat2desk', ('chat2desk.com',)),
 'Umnico': (r'umnico', ('umnico.com',)),
 'Pact': (r'\bpact\b', ('pact.im',)),
 'Radist.Online': (r'radist(?:\.online)?', ('radist.online',)),
 'Callibri': (r'callibri', ('callibri.ru',)),
}
MIS=r'\bident\b|ай.дент|dentalpro|медлок|медфлекс|инфоклиник|medesk|медиалог|\bmedods\b|1с.{0,3}медицин|\bsqns\b'
MED=r'стоматологи|стоматологическ|клиник|медицинск|мед\s*центр|косметологи|медорганизац|медучреждени|лаборатор|диагностическ'
STRONG_MED=r'стоматологи|медицинск|мед\s*центр|косметологи|медорганизац|офтальмологи|медучреждени|пациент|лаборатор|диагностическ'
NEED_PATTERNS=[('Подтверждения и неявки',r'напоминани|подтверждени.{0,25}(?:запис|визит|прием)|обзвон|неявк|не приходят|не доходят|доходимост|пустые окна'),('Возврат пациентов',r'возврат.{0,30}пациент|вернуть пациентов|спящ.{0,20}баз|повторн.{0,20}визит|реактивац'),('Онлайн-запись и перенос',r'онлайн[ -]?запис|перенос.{0,25}(?:запис|визит)|автоматизаци.{0,25}запис|запис.{0,25}автомат'),('Чаты и колл-центр',r'пропущенн.{0,20}(?:звон|обращен)|единый чат|омниканал|мессенджер|рассылк|колл[ -]?центр|автоматизаци.{0,25}коммуникац'),('Внедрение МИС/CRM',r'внедрени.{0,30}(?:мис|crm|автоматизац|систем)|интеграц.{0,30}мис|настройк.{0,25}(?:crm|мис)|автоматизаци.{0,30}(?:клиник|запис|процесс)'),('Запись и обращения',r'записыва\w*\s*(?:пациент|клиент)|запис.{0,20}на\s+прием|консультир\w*\s*(?:пациент|клиент)|входящ\w*\s*(?:звонк|обращен)|обработк\w*\s*(?:заявок|обращен)|подтвержд\w*\s*(?:запис|визит)|напоминан'),('Пациентский поток',r'работа\s+с\s+пациент|пациентопоток|пациентск\w*\s+поток|сопровожд\w*\s+пациент|баз\w*\s+пациент|ведение\s+пациент|запис\w*\s+пациент|консультир\w*\s+пациент|входящ\w*\s+звонк'),('Отзывы',r'сбор.{0,15}отзыв|автомат.{0,25}отзыв|рейтинг.{0,20}карт')]
INTENT=r'ищем|ищу|посоветуйте|подскажите|альтернатив[ауые]|чем пользуетесь|не устраивает|порекомендуйте|кто использует|как автоматизировать|хотим (?:внедрить|подключить|заменить)|планируем (?:внедрить|подключить|заменить)|нужен (?:сервис|бот|модуль)|нужна (?:система|автоматизация)|переходим с|чем заменить'
VENDOR=r'тарифы|оставьте заявку|заказать демо|наша платформа|наш сервис|подключите|бесплатный тест|попробовать бесплатно|получить демо|мы помогаем|наш продукт'
PATIENT=r'ищу клинику|ищу стоматологию|где лечить|где записаться|\bя (?:пациент|записал[а-я]*|лечил[а-я]*|пришел|пришла)|\bмне (?:не перезвонили|не ответили|назначили|поставили диагноз)|\bмой (?:врач|диагноз)|\bмоя (?:болезнь|операция)|как записаться к врачу|болит зуб|личный опыт лечения|не могу записаться|не смогла? записаться'
OFFTOPIC=r'ветеринар|ветклиник|зооклиник|барбершоп|автосервис|ресторан|магазин одежды|салон красоты|фитнес|психолог онлайн'
ARTICLE=r'^(?:как |почему |что такое |топ[ -]?\d|\d+ (?:способ|совет|шаг)|обзор |сравнение |инструкция |руководство )|политика конфиденциальности|договор.оферта|вебинар|документация|пример диалога|демонстрационный|вымышленн'
EVIDENCE=r'кейс|внедрили|внедрение|использу[ею]|пользуе[тм]|подключили|подключен|клиент|отзыв|нам доверяют|перешли на|работает с'
GENERIC_NAME=r'^(?:наша|ваша|частная|медицинская|стоматологическая|клиника|стоматология|медцентр|медицинский центр|сеть клиник|администратор|не определена|тестовая)$'

def norm(s): return re.sub(r'\s+',' ',str(s or '')).strip().lower().replace('ё','е')
def host(url): return (urlsplit(url).hostname or '').lower().removeprefix('www.')
def service_matches(s,url=''):
    h=host(url); return [k for k,(p,ds) in SERVICES.items() if re.search(p,s,re.I) or any(h==d or h.endswith('.'+d) for d in ds)]
def official_vendor(url):
    h=host(url); return any(h==d or h.endswith('.'+d) for _,ds in SERVICES.values() for d in ds)
def named_company(title,text,company=''):
    if company and not re.fullmatch(GENERIC_NAME,norm(company)) and len(company)<=150: return company.strip()
    # Only explicit names attached to organization types, not quoted product names.
    for value in (title,text):
        for m in re.finditer(r'((?:сеть\s+клиник|стоматологическ\w*\s+(?:клиник\w*|центр\w*)|медицинск\w*\s+центр\w*|мед\.?\s*центр\w*|клиник\w*|стоматологи\w*|центр\s+косметологии))\s*[«“"]([^»”"\n]{2,80})[»”"]',value,re.I):
            name=m.group(2).strip()
            if not re.fullmatch(GENERIC_NAME,norm(name)) and not service_matches(norm(name)) and not re.search(MIS,norm(name)) and not re.search(r'наш[аи]|пример|тестов|демо|сервис|программ|пациент',norm(name)): return m.group(1).capitalize()+' «'+name+'»'
    return ''
def age_days(published):
    if not published: return None
    try: return (dt.datetime.now(dt.timezone.utc).date()-dt.date.fromisoformat(str(published)[:10])).days
    except (ValueError,TypeError):
        m=re.fullmatch(r'(\d+)\s+(day|days|hour|hours|minute|minutes|week|weeks|month|months|year|years) ago',norm(published))
        if m: return int(m[1])*({'day':1,'hour':0,'minute':0,'week':7,'month':30,'year':365}[m[2].rstrip('s')])
    return None

def evaluate(title,text,source,company='',url='',published='',company_url=''):
    s=norm(' '.join([title,text,company])); t=norm(title); h=host(url); age=age_days(published)
    services=service_matches(s,url); topics=[label for label,pat in NEED_PATTERNS if re.search(pat,s)]
    org=named_company(title,text,company); vendor=official_vendor(url); catalog=h in ('medihost.ru','reservi.ru') or h.endswith('.medihost.ru'); mis=bool(re.search(MIS,s))
    if not org and (h=='medihost.ru' or h.endswith('.medihost.ru')) and re.fullmatch(r'/clinics/[^/]+_\d+/?',urlsplit(url).path):
        label=re.sub(r'\s*[-–]\s*медихост\s*$','',title,flags=re.I).strip()
        if label and len(label)<=150 and re.search(MED,s): org=label
    def result(score,kind,action): return dict(score=score,reason=kind,action=action,company=org,services=', '.join(services),topics='; '.join(topics),age_days=age)
    def reject(why): return result(0,why,'')
    if not re.search(MED,s) or not re.search(STRONG_MED,s) and not re.search(r'клиник',s): return reject('Не медицинская организация')
    if re.search(r'ветеринар|ветклиник|зооклиник',s) or re.search(OFFTOPIC,s) and not re.search(STRONG_MED,s): return reject('Немедицинский сегмент')
    if re.search(PATIENT,s) or re.search(r'/(?:doctors?|consultations?|diseases?|drugs?|forum|reviews?)(?:/|$)',urlsplit(url).path,re.I) and (h=='medihost.ru' or h.endswith('.medihost.ru')): return reject('Пациентский или медицинский контент')
    if source in ('HH','HH_RSS'):
        if not org or not re.search(r'администратор|оператор|регистратор|координатор|менеджер',t): return reject('Нецелевая вакансия')
        if re.search(r'администратор системы|системный администратор|разработчик|врач|медсестра',t) and not re.search(r'администратор клиники|администратор стоматолог',t): return reject('Нецелевая должность')
        fresh_hh=age is not None and 0<=age<=30
        if topics: return result(78 if fresh_hh else 72,'Вакансия / ручная коммуникация','Проверить обязанности и предложить автоматизацию; использовать корпоративный контакт клиники, не контакт соискателя.')
        return result(70 if fresh_hh else 62,'Вакансия / ручная проверка','Проверить обязанности администратора и актуальность; использовать корпоративный контакт клиники, не контакт соискателя.')
    if catalog:
        if org and not re.search(ARTICLE,t) and re.search(MED,s) and (not (h=='medihost.ru' or h.endswith('.medihost.ru')) or re.fullmatch(r'/clinics/[^/]+_\d+/?',urlsplit(url).path) or re.fullmatch(r'/clinics/\d+/?',urlsplit(url).path)): return result(55,'Каталог / профиль клиники','Проверить профиль и официальный сайт; потребность не подтверждена.')
        return reject('Каталог без конкретной клиники')
    if source=='SEED' and org and services:
        return result(69 if topics else 58,'Публичное упоминание клиента','Проверить актуальный сервис, филиал и официальный контакт; не считать заявкой.')
    if vendor or re.search(VENDOR,s) or re.search(ARTICLE,t):
        if org and services and re.search(EVIDENCE,s) and not re.search(r'пример диалога|демонстрацион|вымышленн|наша платформа|наш сервис|как записаться|интеграции с мис',s): return result(67 if topics else 58,'Кейс / упоминание конкурента','Проверить связь клиники с сервисом и актуальность; найти корпоративный контакт.')
        return reject('Реклама, справка или общий материал')
    intent=bool(re.search(INTENT,s)) and not bool(re.search(r'ищем (?:врача|администратора|медсестру|ассистента|сотрудника)',s)); fresh=age is not None and 0<=age<=30
    if intent and (topics or services):
        reason='Поиск альтернативы' if services else 'Явный запрос решения'
        if org and fresh: return result(95 if services else 92,reason,'Проверить оригинал и лицо, принимающее решение; ответить на публичный запрос.')
        if org and (age is None or 0<=age<=90): return result(78,reason+' / проверить дату','Подтвердить актуальность запроса и корпоративный контакт.')
        if age is not None and (age>90 or age<0): return result(60,'Старый запрос / проверить','Уточнить актуальность; не считать горячим.')
        return result(72,'Запрос / организация не определена','Определить клинику по первоисточнику; не отправлять как горячий лид.')
    if org and services and re.search(EVIDENCE,s): return result(66,'Кейс / упоминание конкурента','Проверить актуальность использования и корпоративный контакт.')
    if org and mis and topics: return result(60,'МИС + профильная потребность','Уточнить текущие процессы и интеграцию.')
    if org and topics: return result(57,'Возможная потребность','Проверить бизнес-контекст, не считать заявкой.')
    return reject('Нет проверяемого бизнес-сигнала')

def contact_search(company):
    return 'https://www.google.com/search?'+urlencode({'q':company+' официальный сайт контакты'}) if company else ''
