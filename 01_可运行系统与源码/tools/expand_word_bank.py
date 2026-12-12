# -*- coding: utf-8 -*-
"""扩充考研英语词库：把精选高频词合并进 data/word_bank.json。

- 词条字段与既有词库一致：word / meaning / example / options
- options[0] 固定为正确释义，其余 3 个为同词性干扰项（从词库其它词条取，确定性生成）
- 已存在的单词自动跳过，重复执行不会产生重复词条

用法：python tools/expand_word_bank.py
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
BANK = BASE / "data" / "word_bank.json"

# 每行：单词|释义|例句
WORDS = """
abandon|v. 放弃；抛弃|He abandoned the plan after the failure.
abnormal|adj. 异常的；反常的|The test showed an abnormal result.
abstract|adj. 抽象的 n. 摘要|The concept is too abstract for beginners.
academic|adj. 学术的；学院的|Her academic record is excellent.
accelerate|v. 加速；促进|The policy aims to accelerate economic growth.
accessible|adj. 可接近的；易得到的|The library is accessible to all students.
accommodate|v. 容纳；适应；提供住处|The hall can accommodate 500 people.
accompany|v. 陪伴；伴随|Thunder usually accompanies lightning.
accomplish|v. 完成；实现|She accomplished the task ahead of time.
accumulate|v. 积累；积聚|Dust accumulated on the old books.
accurate|adj. 准确的；精确的|We need accurate data for the analysis.
accuse|v. 指责；控告|They accused him of cheating in the exam.
acknowledge|v. 承认；致谢|He acknowledged his mistake at once.
acquire|v. 获得；取得|Children acquire language quickly.
adapt|v. 适应；改编|Plants adapt to the changing climate.
adequate|adj. 足够的；适当的|The supply is adequate for the demand.
adjust|v. 调整；适应|Please adjust the seat to your height.
admire|v. 钦佩；欣赏|I admire her courage and honesty.
adopt|v. 采用；收养|The company adopted a new strategy.
advocate|v. 提倡；拥护 n. 拥护者|Many experts advocate stricter rules.
aesthetic|adj. 美学的；审美的|The design has great aesthetic value.
affect|v. 影响；感动|Smoking affects your health.
aggressive|adj. 好斗的；有进取心的|He took an aggressive approach to sales.
alleviate|v. 减轻；缓解|The medicine alleviated her pain.
allocate|v. 分配；拨给|The government allocated funds for education.
ambiguous|adj. 模棱两可的；含糊的|His answer was deliberately ambiguous.
ambitious|adj. 有雄心的；雄心勃勃的|She is ambitious and hard-working.
analyze|v. 分析；解析|We analyzed the survey results carefully.
anonymous|adj. 匿名的；无名的|The donor wished to remain anonymous.
anticipate|v. 预期；预料|We anticipate a rise in demand next year.
apparent|adj. 明显的；表面上的|It soon became apparent that he was lying.
appeal|v. 呼吁；吸引 n. 上诉|The charity appealed for donations.
appreciate|v. 欣赏；感激；理解|I appreciate your help very much.
appropriate|adj. 适当的；恰当的|Wear appropriate clothes for the interview.
approve|v. 批准；赞成|The committee approved the budget.
arbitrary|adj. 任意的；武断的|The decision seemed arbitrary and unfair.
assess|v. 评估；评定|Teachers assess students' progress each term.
assign|v. 分配；指派|The teacher assigned us a new project.
assume|v. 假定；承担|Let us assume the report is correct.
attach|v. 附上；使依附|Please attach your resume to the email.
attain|v. 达到；获得|He attained his goal through hard work.
attribute|v. 把…归因于 n. 属性|She attributes her success to teamwork.
authentic|adj. 真实的；正宗的|The museum displays authentic relics.
available|adj. 可获得的；有空的|Tickets are available at the door.
aware|adj. 意识到的；知道的|Are you aware of the new rules?
barrier|n. 障碍；屏障|Language can be a barrier to communication.
beneficial|adj. 有益的；有利的|Regular exercise is beneficial to health.
bias|n. 偏见；倾向|The report shows a clear bias against small firms.
boost|v. 促进；提高 n. 提升|The new policy will boost consumer confidence.
boundary|n. 边界；界限|The river forms the boundary between two provinces.
brief|adj. 简短的 v. 简要介绍|He gave a brief account of the meeting.
budget|n. 预算|The project ran over budget.
calculate|v. 计算；估计|We calculated the total cost of the trip.
campaign|n. 运动；战役|The campaign raised public awareness of pollution.
capacity|n. 容量；能力|The factory has doubled its production capacity.
capture|v. 捕获；吸引 n. 捕获|The photo captures the beauty of the lake.
casual|adj. 随意的；偶然的|He wore casual clothes to the party.
cease|v. 停止；终止|The company ceased production last month.
challenge|n. 挑战 v. 质疑|Climate change is a global challenge.
characterize|v. 以…为特征；描述|The period is characterized by rapid growth.
cite|v. 引用；举例|She cited several studies to support her view.
clarify|v. 澄清；阐明|Could you clarify what you mean by that?
classify|v. 分类；归类|Books are classified by subject.
collapse|v. 倒塌；崩溃|The bridge collapsed under the weight.
commence|v. 开始；着手|The ceremony will commence at nine.
commit|v. 承诺；犯（错）|He committed himself to finishing the work.
commodity|n. 商品；日用品|Oil is a key commodity in world trade.
compensate|v. 补偿；弥补|The company compensated customers for the delay.
competent|adj. 有能力的；胜任的|She is a competent manager.
complement|v. 补充；与…相配|The two approaches complement each other.
comply|v. 遵守；服从|All factories must comply with the new standards.
component|n. 组成部分；部件|The engine has few moving components.
comprise|v. 包含；由…组成|The committee comprises ten members.
compromise|n. 妥协 v. 折中|They reached a compromise after long talks.
conceal|v. 隐藏；隐瞒|He could not conceal his disappointment.
concentrate|v. 集中；专心|It is hard to concentrate in a noisy room.
conclude|v. 得出结论；结束|The study concluded that the method works.
condemn|v. 谴责；宣告有罪|Leaders condemned the attack.
confine|v. 限制；禁闭|Please confine your remarks to the topic.
confirm|v. 确认；证实|The results confirmed our prediction.
conflict|n. 冲突 v. 抵触|The two reports conflict with each other.
conform|v. 遵守；符合|Products must conform to safety rules.
confront|v. 面对；对抗|We must confront the problem directly.
consecutive|adj. 连续的；连贯的|It rained for three consecutive days.
consent|n. 同意 v. 允许|The child needs parental consent.
conserve|v. 保护；节约|We should conserve water and energy.
considerable|adj. 相当大的；重要的|The project required considerable effort.
consist|v. 由…组成；在于|The course consists of ten lessons.
constant|adj. 不断的；恒定的|The machine needs constant attention.
constitute|v. 构成；组成|Women constitute half of the workforce.
constrain|v. 限制；约束|Limited funds constrained the research.
consult|v. 咨询；查阅|You should consult a doctor first.
consume|v. 消耗；消费|This device consumes little power.
contemporary|adj. 当代的；同时代的|The gallery shows contemporary art.
contradict|v. 反驳；与…矛盾|The new data contradict the earlier report.
contribute|v. 贡献；促成|Many people contributed to the project.
controversy|n. 争论；争议|The plan caused much controversy.
conventional|adj. 传统的；常规的|Conventional methods are cheaper here.
convert|v. 转换；转变|They converted the barn into a studio.
convey|v. 传达；运送|Words cannot convey how grateful I am.
convince|v. 说服；使确信|He convinced me to join the team.
cooperate|v. 合作；配合|The two labs cooperated on the study.
coordinate|v. 协调 n. 坐标|We must coordinate our efforts.
cope|v. 应对；处理|She copes well with pressure.
core|n. 核心 adj. 核心的|Trust is at the core of teamwork.
corporate|adj. 公司的；法人的|Corporate profits rose sharply.
correspond|v. 符合；通信|The results correspond with our expectations.
corrupt|adj. 腐败的 v. 腐蚀|The official was accused of corrupt practices.
crucial|adj. 至关重要的|Timing is crucial in this experiment.
cultivate|v. 培养；耕作|Schools should cultivate independent thinking.
curb|v. 控制；抑制|The city curbed traffic during the holiday.
decade|n. 十年|The industry changed greatly over a decade.
decline|v. 下降；拒绝 n. 衰退|Sales declined for the third month.
dedicate|v. 献身；致力于|She dedicated her life to research.
defect|n. 缺陷；不足|The product was returned because of a defect.
deficiency|n. 缺乏；缺陷|Vitamin deficiency can cause illness.
definite|adj. 明确的；确定的|We need a definite answer by Friday.
delegate|v. 授权；委派 n. 代表|A good manager knows how to delegate.
deliberate|adj. 故意的；深思熟虑的|The damage was deliberate.
demonstrate|v. 证明；演示|The experiment demonstrates the principle.
denote|v. 表示；意味着|In this chart, red denotes risk.
deny|v. 否认；拒绝给予|He denied taking the money.
depict|v. 描绘；描述|The painting depicts a winter scene.
deprive|v. 剥夺；使丧失|The war deprived many children of schooling.
derive|v. 源自；获得|The word derives from Latin.
descend|v. 下降；下来|The plane began to descend.
designate|v. 指定；命名|The area was designated a nature reserve.
desirable|adj. 可取的；值得拥有的|It is desirable to book early.
deteriorate|v. 恶化；变坏|His health deteriorated quickly.
determine|v. 决定；查明|We must determine the cause of the error.
deviate|v. 偏离；背离|Do not deviate from the plan.
devote|v. 致力于；献身|He devoted his spare time to volunteering.
diminish|v. 减少；削弱|The pain diminished after a week.
discard|v. 丢弃；抛弃|Please discard old files.
discipline|n. 纪律；学科 v. 训练|Self-discipline is the key to progress.
disclose|v. 揭露；透露|The company refused to disclose the data.
discriminate|v. 区别；歧视|It is illegal to discriminate by age.
dismiss|v. 解雇；驳回|The court dismissed the case.
displace|v. 取代；使离开家园|Robots may displace some workers.
dispose|v. 处理；处置|Please dispose of waste properly.
dispute|n. 争论 v. 质疑|The two sides settled the dispute.
disrupt|v. 扰乱；中断|Heavy snow disrupted traffic.
distinct|adj. 明显的；不同的|There are two distinct groups.
distort|v. 歪曲；使变形|The report distorted the facts.
diverse|adj. 多样的；不同的|The city has a diverse population.
domestic|adj. 国内的；家庭的|Domestic demand remained strong.
dominate|v. 支配；占主导|A few firms dominate the market.
drastic|adj. 激烈的；极端的|The plan needs drastic changes.
duration|n. 持续时间|The duration of the course is six weeks.
dynamic|adj. 动态的；有活力的|The market is highly dynamic.
elaborate|adj. 精心制作的 v. 详述|He gave an elaborate explanation.
eligible|adj. 有资格的；合格的|Only residents are eligible to vote.
eliminate|v. 消除；淘汰|We must eliminate waste in the process.
embrace|v. 拥抱；接受|The company embraced new technology.
emerge|v. 出现；浮现|New evidence has emerged.
emphasize|v. 强调；着重|The teacher emphasized the main point.
empirical|adj. 经验的；实证的|The claim lacks empirical support.
enable|v. 使能够；使可能|The tool enables faster analysis.
encounter|v. 遇到 n. 遭遇|We encountered several problems.
endure|v. 忍受；持续|The building endured many storms.
enforce|v. 执行；强制|Police enforce traffic laws.
enhance|v. 提高；增强|Good lighting enhances the display.
enormous|adj. 巨大的；庞大的|The project cost an enormous sum.
ensure|v. 确保；保证|Please ensure the door is locked.
entail|v. 需要；牵涉|The job entails a lot of travel.
enterprise|n. 企业；事业|Small enterprises create many jobs.
entitle|v. 使有资格；给…命名|The ticket entitles you to a free drink.
enumerate|v. 列举；枚举|He enumerated the main reasons.
equivalent|adj. 相等的 n. 等价物|One mile is roughly equivalent to 1.6 km.
eradicate|v. 根除；消灭|The campaign aims to eradicate the disease.
essential|adj. 必要的；本质的|Water is essential to life.
establish|v. 建立；确立|The school was established in 1952.
estimate|v. 估计 n. 估算|Experts estimate the cost at ten million.
ethical|adj. 道德的；伦理的|The experiment raised ethical questions.
evaluate|v. 评价；评估|We evaluate each proposal carefully.
evident|adj. 明显的；显然的|It is evident that he is tired.
evolve|v. 演变；进化|The system evolved over ten years.
exceed|v. 超过；超越|Do not exceed the speed limit.
exceptional|adj. 异常的；杰出的|She showed exceptional talent.
excess|n. 过量 adj. 过量的|Excess sugar harms health.
exclude|v. 排除；排斥|The price excludes tax.
exploit|v. 开发；利用；剥削|We should exploit solar energy.
explicit|adj. 明确的；清楚的|The rules are explicit on this point.
exposure|n. 暴露；曝光|Long exposure to sun damages skin.
extensive|adj. 广泛的；大量的|The report is based on extensive research.
external|adj. 外部的；外来的|The company hired an external auditor.
extract|v. 提取；摘录 n. 摘录|The machine extracts oil from seeds.
facilitate|v. 促进；使便利|The new bridge facilitates trade.
faculty|n. 才能；全体教员|The faculty approved the new course.
feasible|adj. 可行的；行得通的|The plan is technically feasible.
feature|n. 特征 v. 以…为特色|The phone has a useful feature.
flexible|adj. 灵活的；可弯曲的|Working hours are flexible here.
fluctuate|v. 波动；起伏|Prices fluctuate with demand.
formulate|v. 制定；阐述|They formulated a new policy.
foster|v. 培养；促进|Schools should foster curiosity.
fragile|adj. 脆弱的；易碎的|The peace agreement is fragile.
framework|n. 框架；结构|The law provides a legal framework.
fulfill|v. 履行；实现|He fulfilled his promise.
generate|v. 产生；生成|The plant generates electricity.
genuine|adj. 真正的；真诚的|She showed genuine interest.
gradual|adj. 逐渐的；渐进的|There was a gradual improvement.
grant|v. 授予；同意 n. 拨款|The university granted him a scholarship.
grasp|v. 抓住；理解|He quickly grasped the idea.
guarantee|v. 保证 n. 担保|We guarantee delivery within three days.
hierarchy|n. 等级制度；层级|The company has a flat hierarchy.
highlight|v. 突出；强调 n. 亮点|The report highlights three risks.
hinder|v. 阻碍；妨碍|Bad weather hindered the rescue.
identical|adj. 完全相同的|The two samples are identical.
identify|v. 识别；确认|We must identify the cause first.
illustrate|v. 说明；举例|The chart illustrates the trend.
immune|adj. 免疫的；免除的|Vaccines make people immune to the virus.
implement|v. 实施 n. 工具|The school implemented a new timetable.
implication|n. 影响；含义|The findings have important implications.
impose|v. 强加；征收|The city imposed a fine on offenders.
incentive|n. 激励；动机|Bonuses are a strong incentive.
incorporate|v. 合并；包含|The design incorporates local elements.
indicate|v. 表明；指示|The data indicate a clear trend.
induce|v. 引起；诱使|The drug induces sleep.
inevitable|adj. 不可避免的|Some delay seems inevitable.
infer|v. 推断；推论|We can infer his motive from the letter.
inflation|n. 通货膨胀|Inflation remained under control.
inherent|adj. 固有的；内在的|Risk is inherent in any investment.
inherit|v. 继承；遗传|She inherited the farm from her father.
inhibit|v. 抑制；阻止|Fear can inhibit learning.
initial|adj. 最初的 n. 首字母|The initial results were promising.
initiative|n. 主动性；倡议|She took the initiative to help.
innovation|n. 创新；革新|Innovation drives long-term growth.
insight|n. 洞察力；见解|The book offers useful insights.
inspect|v. 检查；视察|Officials inspected the factory.
inspire|v. 激励；启发|His story inspired many students.
install|v. 安装；任命|We installed the software yesterday.
instance|n. 例子；实例|Take this case as an instance.
institute|n. 机构 v. 设立|The institute funds basic research.
integrate|v. 整合；融入|The system integrates several tools.
integrity|n. 诚信；完整|He is a man of integrity.
intense|adj. 强烈的；紧张的|There was intense competition.
interact|v. 互动；相互作用|Students interact in small groups.
interpret|v. 解释；口译|How do you interpret the result?
intervene|v. 干预；介入|The government intervened in the market.
intrinsic|adj. 内在的；本质的|Reading has intrinsic value.
investigate|v. 调查；研究|Police are investigating the case.
invoke|v. 援引；调用|He invoked the law in his defense.
isolate|v. 隔离；孤立|The village was isolated by snow.
justify|v. 证明…正当|Nothing can justify such waste.
launch|v. 发射；发起 n. 发布|They launched a new product.
legacy|n. 遗产；遗留问题|The reform left a lasting legacy.
legitimate|adj. 合法的；合理的|He had a legitimate reason to complain.
liberal|adj. 自由的；开明的|The college has a liberal atmosphere.
likewise|adv. 同样地；也|Likewise, the second test failed.
literacy|n. 读写能力；素养|The program improved adult literacy.
maintain|v. 维持；主张|We must maintain high standards.
manipulate|v. 操纵；操作|He tried to manipulate the results.
mature|adj. 成熟的 v. 成熟|She is mature for her age.
maximize|v. 使最大化|We aim to maximize efficiency.
mechanism|n. 机制；机械装置|The body has a defense mechanism.
merge|v. 合并；融合|The two firms merged last year.
merit|n. 优点；价值|The plan has both merits and risks.
migrate|v. 迁移；移居|Birds migrate south in winter.
minimize|v. 使最小化|We must minimize the risk of error.
modify|v. 修改；改良|The design was modified twice.
monitor|v. 监控 n. 显示器|We monitor the system daily.
motive|n. 动机；目的|What was his motive for leaving?
mutual|adj. 相互的；共同的|They share a mutual interest in music.
negotiate|v. 谈判；协商|The two sides negotiated for weeks.
neutral|adj. 中立的；中性的|The judge must remain neutral.
notion|n. 概念；观念|The notion of progress is complex.
objective|n. 目标 adj. 客观的|Our objective is to cut costs.
obligation|n. 义务；责任|Parents have an obligation to children.
obscure|adj. 模糊的 v. 使模糊|The meaning of the poem is obscure.
obtain|v. 获得；得到|You need permission to obtain the data.
obvious|adj. 明显的；显然的|The answer is obvious.
occupy|v. 占据；占用|The books occupy two shelves.
offset|v. 抵消；弥补|Savings offset the higher price.
ongoing|adj. 进行中的；持续的|The project is still ongoing.
oppose|v. 反对；对抗|Many residents oppose the plan.
optimize|v. 优化；使最优|We optimize the schedule each week.
outcome|n. 结果；成果|The outcome exceeded expectations.
overall|adj. 总体的 adv. 总体上|Overall, the results are good.
overwhelm|v. 压倒；使不知所措|She was overwhelmed by the response.
participate|v. 参加；参与|All students may participate.
passive|adj. 被动的；消极的|He took a passive role in the debate.
perceive|v. 察觉；理解|People perceive risk differently.
perspective|n. 视角；观点|Try to see it from her perspective.
phase|n. 阶段 v. 分阶段进行|The project entered a new phase.
phenomenon|n. 现象|This is a common social phenomenon.
portion|n. 部分；一份|A portion of the profit goes to charity.
possess|v. 拥有；具有|He possesses great patience.
potential|adj. 潜在的 n. 潜力|The market has huge potential.
precise|adj. 精确的；准确的|We need precise measurements.
predict|v. 预测；预言|Experts predict slower growth.
preliminary|adj. 初步的；预备的|These are preliminary findings.
preserve|v. 保存；保护|We must preserve the old town.
prevail|v. 盛行；获胜|Common sense finally prevailed.
priority|n. 优先；重点|Safety is our top priority.
proceed|v. 继续进行；着手|We may proceed with the plan.
profound|adj. 深刻的；深远的|The reform had a profound effect.
prohibit|v. 禁止；阻止|Smoking is prohibited here.
promote|v. 促进；提升；推销|The campaign promotes healthy eating.
proportion|n. 比例；部分|A large proportion of students agreed.
prospect|n. 前景；可能性|The job prospects are good.
provoke|v. 激起；挑衅|His remarks provoked anger.
pursue|v. 追求；从事|She pursued a career in law.
qualify|v. 取得资格；限定|He qualified as a doctor last year.
quote|v. 引用 n. 报价|She quoted a line from the poem.
radical|adj. 根本的；激进的|The plan needs radical reform.
random|adj. 随机的；任意的|We selected 100 people at random.
rational|adj. 理性的；合理的|Try to make a rational decision.
recession|n. 经济衰退|The country slipped into recession.
recruit|v. 招募；招收|The firm is recruiting engineers.
refine|v. 精炼；改进|We refined the model after testing.
reflect|v. 反映；反射；思考|The data reflect real demand.
reform|n. 改革 v. 改革|The reform improved efficiency.
refrain|v. 抑制；避免|Please refrain from smoking.
regime|n. 制度；政权|The new regime promised change.
regulate|v. 管理；调节|Laws regulate the market.
reinforce|v. 加强；巩固|The results reinforce our view.
reject|v. 拒绝；否决|The committee rejected the proposal.
relevant|adj. 相关的；切题的|Please provide relevant documents.
reliable|adj. 可靠的；可信的|We need reliable evidence.
relieve|v. 减轻；缓解|The medicine relieved the pain.
rely|v. 依赖；信赖|We rely on accurate data.
remarkable|adj. 显著的；非凡的|She made remarkable progress.
remedy|n. 补救办法 v. 补救|There is no simple remedy for this.
render|v. 使成为；提供|The accident rendered the road unusable.
represent|v. 代表；表示|The chart represents monthly sales.
resemble|v. 相似；类似|The two designs resemble each other.
reserve|v. 预订；保留 n. 储备|Please reserve a table for two.
reside|v. 居住；属于|He resides in the city center.
resist|v. 抵抗；抵制|The material resists heat.
resolve|v. 解决；决心|They resolved the dispute quickly.
respond|v. 回应；反应|She responded to the email at once.
restore|v. 恢复；修复|The old house was restored.
restrain|v. 抑制；约束|He could not restrain his anger.
restrict|v. 限制；约束|Access is restricted to staff.
retain|v. 保留；保持|The company retained its best staff.
reveal|v. 揭示；显露|The survey revealed a clear trend.
revenue|n. 收入；税收|Revenue grew by ten percent.
reverse|v. 颠倒；撤销 adj. 相反的|The court reversed the decision.
revise|v. 修订；复习|We revised the plan after feedback.
rigid|adj. 僵硬的；严格的|The rules are too rigid.
rigorous|adj. 严格的；严谨的|The study used rigorous methods.
satisfy|v. 满足；使满意|The result satisfied the client.
scarce|adj. 缺乏的；稀少的|Clean water is scarce here.
scenario|n. 设想；情形|Consider the worst-case scenario.
scheme|n. 计划；方案|The scheme helps young farmers.
scope|n. 范围；余地|The scope of the study is limited.
secure|adj. 安全的 v. 获得|We secured funding for the project.
sensitive|adj. 敏感的；灵敏的|This is a sensitive issue.
sequence|n. 顺序；序列|Follow the steps in sequence.
severe|adj. 严重的；严厉的|The storm caused severe damage.
significant|adj. 重要的；显著的|There was a significant improvement.
simultaneous|adj. 同时的|The two events were simultaneous.
sophisticated|adj. 复杂的；精密的|The device uses sophisticated software.
specific|adj. 具体的；特定的|Please give a specific example.
spectrum|n. 范围；光谱|The party covers a wide spectrum of views.
speculate|v. 推测；投机|Reporters speculated about the cause.
stability|n. 稳定；稳定性|Economic stability is essential.
stagnant|adj. 停滞的；不流动的|Wages remained stagnant for years.
status|n. 地位；状态|Check the status of your order.
stimulate|v. 刺激；激励|Tax cuts may stimulate demand.
strategy|n. 策略；战略|We need a long-term strategy.
subsequent|adj. 随后的；后来的|Subsequent tests confirmed it.
subsidy|n. 补贴；津贴|Farmers receive a fuel subsidy.
substantial|adj. 大量的；实质的|There is substantial evidence.
substitute|n. 替代品 v. 代替|You can substitute oil for butter.
sufficient|adj. 充足的；足够的|We have sufficient time.
supplement|v. 补充 n. 补充物|He supplements his income by teaching.
suppress|v. 压制；抑制|The drug suppresses the immune response.
survive|v. 幸存；存活|Few plants survive in the desert.
suspend|v. 暂停；悬挂|The service was suspended for repair.
sustain|v. 维持；支撑|We cannot sustain this pace.
tackle|v. 处理；解决|We must tackle the root cause.
target|n. 目标 v. 瞄准|The company missed its sales target.
temporary|adj. 临时的；暂时的|This is a temporary solution.
tendency|n. 倾向；趋势|There is a tendency to overspend.
terminate|v. 终止；结束|The contract was terminated early.
theme|n. 主题；题目|The theme of the meeting is cooperation.
thereby|adv. 因此；从而|He resigned, thereby ending the dispute.
thorough|adj. 彻底的；详尽的|We need a thorough check.
threshold|n. 门槛；界限|Income above the threshold is taxed.
tolerate|v. 容忍；耐受|The plant tolerates dry soil.
trace|v. 追踪 n. 痕迹|We traced the error to one file.
transfer|v. 转移；调动 n. 转让|He transferred to another department.
transform|v. 转变；改造|The internet transformed communication.
transmit|v. 传输；传播|The tower transmits signals.
transparent|adj. 透明的；透明的|The process should be transparent.
trigger|v. 引发 n. 扳机|The report triggered a debate.
undergo|v. 经历；接受|The building underwent repairs.
undermine|v. 削弱；损害|Rumors undermined public trust.
undertake|v. 承担；着手|We undertook a long study.
unique|adj. 独特的；唯一的|Each fingerprint is unique.
universal|adj. 普遍的；通用的|Education is a universal right.
update|v. 更新 n. 更新|Please update your contact details.
urge|v. 敦促 n. 冲动|Doctors urge people to exercise.
utilize|v. 利用；使用|We should utilize existing resources.
valid|adj. 有效的；正当的|The ticket is valid for one month.
vanish|v. 消失；突然不见|The ship vanished in the fog.
variable|adj. 可变的 n. 变量|The results were highly variable.
vast|adj. 广阔的；巨大的|The desert covers a vast area.
verify|v. 核实；验证|Please verify the figures.
violate|v. 违反；侵犯|The firm violated safety rules.
virtual|adj. 虚拟的；实际上的|Students use a virtual lab.
visible|adj. 可见的；明显的|The mountain is visible from here.
vital|adj. 至关重要的；生命的|Sleep is vital for health.
vulnerable|adj. 易受伤害的；脆弱的|Old systems are vulnerable to attack.
welfare|n. 福利；幸福|The law protects animal welfare.
withdraw|v. 撤回；提取|He withdrew his application.
witness|n. 目击者 v. 目睹|We witnessed a great change.
"""

POS_RE = re.compile(r"^(?:n|v|adj|adv|prep|conj|pron)\.\s*")


def gloss(meaning: str) -> str:
    """取释义的中文主体（去掉词性前缀，取第一个义项）。"""
    text = POS_RE.sub("", meaning.strip())
    return re.split(r"[；;，,]", text)[0].strip() or text


def build_options(word: str, meaning: str, others: list[str]) -> list[str]:
    correct = gloss(meaning)
    rng = random.Random(f"grad-{word}")
    pool = [g for g in others if g and g != correct]
    picks: list[str] = []
    while pool and len(picks) < 3:
        choice = pool.pop(rng.randrange(len(pool)))
        if choice not in picks:
            picks.append(choice)
    while len(picks) < 3:
        picks.append("以上都不对" if len(picks) % 2 else "无此含义")
    return [correct] + picks


def main() -> None:
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    curated: dict[str, tuple[str, str]] = {}
    for line in WORDS.strip().splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        word, meaning, example = (part.strip() for part in line.split("|", 2))
        curated[word.lower()] = (meaning, example)

    # 优先级：1 = 考研精选高频词（优先进入每日计划）；2 = 既有演示词（排在其后）
    known: set[str] = set()
    added = []
    for item in bank:
        word = item["word"].strip()
        known.add(word.lower())
        item["priority"] = 1 if word.lower() in curated else 2
    for word, (meaning, example) in curated.items():
        if word in known:
            continue
        known.add(word)
        added.append({"word": word, "meaning": meaning, "example": example, "priority": 1})

    all_glosses = [gloss(item.get("meaning", "")) for item in bank] + [gloss(item["meaning"]) for item in added]
    for item in added:
        item["options"] = build_options(item["word"], item["meaning"], all_glosses)

    bank.extend(added)
    BANK.write_text(json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    priority_1 = sum(1 for item in bank if item.get("priority") == 1)
    print(f"本次新增 {len(added)} 词，词库合计 {len(bank)} 词（考研精选 {priority_1} 词）。")


if __name__ == "__main__":
    main()
