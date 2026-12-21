// 数组读（出现在赋值右侧）：越界检查发生在读取处。
int main(int i) {
  int a[5];
  int x;
  x = a[i];       //@ expect: bug
  return x;
}
